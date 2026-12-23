"""SQLite: índice de archivos, historial de operaciones (para deshacer), reglas y alias."""
from __future__ import annotations

import os
import sqlite3
import time

from . import normalize as N
from .models import Track

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY,
  path TEXT UNIQUE NOT NULL,
  dir TEXT NOT NULL,
  name TEXT NOT NULL,
  ext TEXT,
  size INTEGER,
  mtime REAL,
  is_audio INTEGER,
  root TEXT,
  artist TEXT, albumartist TEXT, composer TEXT, album TEXT, title TEXT,
  year TEXT, track TEXT, genre TEXT,
  duration REAL, bitrate INTEGER
);
CREATE INDEX IF NOT EXISTS ix_files_dir ON files(dir);
CREATE TABLE IF NOT EXISTS batches(
  id INTEGER PRIMARY KEY, ts REAL, artist TEXT, dest TEXT, mode TEXT,
  files INTEGER DEFAULT 0, bytes INTEGER DEFAULT 0, status TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS ops(
  id INTEGER PRIMARY KEY, batch_id INTEGER, seq INTEGER, kind TEXT,
  src TEXT, dst TEXT, size INTEGER, hash TEXT, undone INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_ops_batch ON ops(batch_id);
CREATE TABLE IF NOT EXISTS rules(
  id INTEGER PRIMARY KEY, artist TEXT, akey TEXT UNIQUE, dest TEXT, mode TEXT,
  include_collabs INTEGER DEFAULT 1, auto_inbox INTEGER DEFAULT 1, created REAL, last_run REAL
);
CREATE TABLE IF NOT EXISTS aliases(id INTEGER PRIMARY KEY, names TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS short_audio(path TEXT PRIMARY KEY, size INTEGER, mtime REAL, duration REAL);
CREATE TABLE IF NOT EXISTS quality(
  path TEXT PRIMARY KEY, size INTEGER, mtime REAL, sr INTEGER, duration REAL, cutoff REAL, cliff INTEGER,
  level TEXT, title TEXT, detail TEXT, peak REAL, rms REAL, clipped REAL, fp BLOB, analyzed REAL, error TEXT,
  bpm REAL, camelot TEXT, keyname TEXT, keyconf REAL, energy INTEGER, features BLOB
);
CREATE TABLE IF NOT EXISTS crates(
  id INTEGER PRIMARY KEY, name TEXT, folder TEXT, smart INTEGER, rules TEXT, auto INTEGER DEFAULT 0,
  created REAL, position INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS crate_items(crate_id INTEGER, path TEXT, pos INTEGER, PRIMARY KEY(crate_id, path));
CREATE TABLE IF NOT EXISTS grids(path TEXT PRIMARY KEY, bpm REAL, offset REAL, locked INTEGER DEFAULT 0, source TEXT,
  updated REAL);
CREATE TABLE IF NOT EXISTS cues(id INTEGER PRIMARY KEY, path TEXT, slot INTEGER, pos REAL, name TEXT, color TEXT,
  auto INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS cues_path ON cues(path);
"""

QUALITY_COLS = ("path", "size", "mtime", "sr", "duration", "cutoff", "cliff", "level", "title", "detail", "peak",
                "rms", "clipped", "fp", "analyzed", "error", "bpm", "camelot", "keyname", "keyconf", "energy",
                "features")

TRACK_COLS = ("id", "path", "dir", "name", "ext", "size", "mtime", "is_audio", "root", "artist", "albumartist",
              "composer", "album", "title", "year", "track", "genre", "duration", "bitrate", "origin")


def _like_prefix(prefix: str) -> str:
    p = prefix.rstrip("\\/") + os.sep
    return p.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


class DB:
    def __init__(self, path: str):
        self.path = path
        with self.connect() as con:
            con.executescript(SCHEMA)
            cols = {r["name"] for r in con.execute("PRAGMA table_info(files)").fetchall()}
            if "origin" not in cols:
                con.execute("ALTER TABLE files ADD COLUMN origin TEXT")
            qcols = {r["name"] for r in con.execute("PRAGMA table_info(quality)").fetchall()}
            for name, typ in (("bpm", "REAL"), ("camelot", "TEXT"), ("keyname", "TEXT"), ("keyconf", "REAL"),
                              ("energy", "INTEGER"), ("features", "BLOB")):
                if name not in qcols:
                    con.execute(f"ALTER TABLE quality ADD COLUMN {name} {typ}")

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        return con

    # -- índice -----------------------------------------------------------------
    def load_tracks(self) -> list[Track]:
        with self.connect() as con:
            rows = con.execute(f"SELECT {', '.join(TRACK_COLS)} FROM files").fetchall()
        out = []
        for r in rows:
            out.append(Track(
                id=r["id"], path=r["path"], dir=r["dir"], name=r["name"], ext=r["ext"] or "",
                size=r["size"] or 0, mtime=r["mtime"] or 0.0, is_audio=bool(r["is_audio"]), root=r["root"] or "",
                artist=r["artist"] or "", albumartist=r["albumartist"] or "", composer=r["composer"] or "",
                album=r["album"] or "", title=r["title"] or "", year=r["year"] or "", track=r["track"] or "",
                genre=r["genre"] or "", duration=r["duration"] or 0.0, bitrate=r["bitrate"] or 0,
                origin=r["origin"] or "",
            ))
        return out

    def existing_under(self, con: sqlite3.Connection, root: str) -> dict[str, tuple[int, int, float]]:
        rows = con.execute("SELECT id, path, size, mtime FROM files WHERE path LIKE ? ESCAPE '!'",
                           (_like_prefix(root),)).fetchall()
        return {r["path"]: (r["id"], r["size"], r["mtime"]) for r in rows}

    def upsert(self, con: sqlite3.Connection, rows: list[dict]) -> None:
        cols = [c for c in TRACK_COLS if c != "id"]
        sql = (f"INSERT INTO files({', '.join(cols)}) VALUES({', '.join('?' * len(cols))}) "
               f"ON CONFLICT(path) DO UPDATE SET "
               + ", ".join(f"{c}=excluded.{c}" if c != "origin" else "origin=COALESCE(excluded.origin, files.origin)"
                           for c in cols if c != "path"))
        con.executemany(sql, [tuple(r.get(c) for c in cols) for r in rows])

    def delete_ids(self, con: sqlite3.Connection, ids: list[int]) -> None:
        con.executemany("DELETE FROM files WHERE id=?", [(i,) for i in ids])

    def prune_outside(self, roots: list[str]) -> int:
        with self.connect() as con:
            rows = con.execute("SELECT id, path FROM files").fetchall()
            norm = [os.path.normcase(os.path.normpath(r)).rstrip("\\/") + os.sep for r in roots]
            dead = [r["id"] for r in rows
                    if not any(os.path.normcase(r["path"]).startswith(n) for n in norm)]
            self.delete_ids(con, dead)
        return len(dead)

    def count_audio(self) -> int:
        with self.connect() as con:
            return con.execute("SELECT COUNT(*) FROM files WHERE is_audio=1").fetchone()[0]

    # -- reubicar filas tras mover ----------------------------------------------
    def relocate_file(self, con: sqlite3.Connection, src: str, dst: str, root: str | None = None) -> None:
        d, n = os.path.split(dst)
        con.execute("DELETE FROM files WHERE path=?", (dst,))
        con.execute("DELETE FROM quality WHERE path=?", (dst,))
        con.execute("UPDATE quality SET path=? WHERE path=?", (dst, src))
        con.execute("UPDATE OR REPLACE crate_items SET path=? WHERE path=?", (dst, src))
        self._move_marks(con, src, dst)
        if root is None:
            con.execute("UPDATE files SET path=?, dir=?, name=? WHERE path=?", (dst, d, n, src))
        else:
            con.execute("UPDATE files SET path=?, dir=?, name=?, root=? WHERE path=?", (dst, d, n, root, src))

    def relocate_dir(self, con: sqlite3.Connection, src: str, dst: str, root: str | None = None) -> None:
        src = src.rstrip("\\/")
        dst = dst.rstrip("\\/")
        rows = con.execute("SELECT id, path FROM files WHERE path LIKE ? ESCAPE '!'", (_like_prefix(src),)).fetchall()
        for r in rows:
            newp = dst + r["path"][len(src):]
            d, n = os.path.split(newp)
            con.execute("DELETE FROM files WHERE path=? AND id<>?", (newp, r["id"]))
            if root is None:
                con.execute("UPDATE files SET path=?, dir=?, name=? WHERE id=?", (newp, d, n, r["id"]))
            else:
                con.execute("UPDATE files SET path=?, dir=?, name=?, root=? WHERE id=?", (newp, d, n, root, r["id"]))
            con.execute("UPDATE OR REPLACE quality SET path=? WHERE path=?", (newp, r["path"]))
            con.execute("UPDATE OR REPLACE crate_items SET path=? WHERE path=?", (newp, r["path"]))
            self._move_marks(con, r["path"], newp)

    @staticmethod
    def _move_marks(con: sqlite3.Connection, src: str, dst: str) -> None:
        """El grid y los cues van con la canción."""
        con.execute("DELETE FROM grids WHERE path=? AND ?<>?", (dst, src, dst))
        con.execute("UPDATE grids SET path=? WHERE path=?", (dst, src))
        con.execute("DELETE FROM cues WHERE path=? AND ?<>?", (dst, src, dst))
        con.execute("UPDATE cues SET path=? WHERE path=?", (dst, src))

    def copy_row(self, con: sqlite3.Connection, src: str, dst: str, root: str | None = None) -> None:
        r = con.execute(f"SELECT {', '.join(TRACK_COLS)} FROM files WHERE path=?", (src,)).fetchone()
        if not r:
            return
        row = dict(r)
        d, n = os.path.split(dst)
        row.update(path=dst, dir=d, name=n)
        if root is not None:
            row["root"] = root
        self.upsert(con, [row])
        rest = ", ".join(QUALITY_COLS[1:])
        con.execute(f"INSERT OR REPLACE INTO quality(path, {rest}) SELECT ?, {rest} FROM quality WHERE path=?",
                    (dst, src))
        con.execute("INSERT OR REPLACE INTO grids(path, bpm, offset, locked, source, updated) "
                    "SELECT ?, bpm, offset, locked, source, updated FROM grids WHERE path=?", (dst, src))
        con.execute("DELETE FROM cues WHERE path=?", (dst,))
        con.execute("INSERT INTO cues(path, slot, pos, name, color, auto) "
                    "SELECT ?, slot, pos, name, color, auto FROM cues WHERE path=?", (dst, src))

    def remove_path(self, con: sqlite3.Connection, path: str) -> None:
        con.execute("DELETE FROM files WHERE path=?", (path,))
        con.execute("DELETE FROM quality WHERE path=?", (path,))
        con.execute("DELETE FROM grids WHERE path=?", (path,))
        con.execute("DELETE FROM cues WHERE path=?", (path,))

    def forget(self, paths: list[str]) -> None:
        """Quita del índice, del análisis y de los cajones archivos que ya no existen."""
        with self.connect() as con:
            for p in paths:
                self.remove_path(con, p)
                con.execute("DELETE FROM crate_items WHERE path=?", (p,))

    # -- historial ----------------------------------------------------------------
    def create_batch(self, artist: str, dest: str, mode: str) -> int:
        with self.connect() as con:
            cur = con.execute("INSERT INTO batches(ts, artist, dest, mode, status) VALUES(?,?,?,?,?)",
                              (time.time(), artist, dest, mode, "en curso"))
            return int(cur.lastrowid)

    def add_op(self, con: sqlite3.Connection, batch_id: int, seq: int, kind: str, src: str, dst: str,
               size: int = 0, hsh: str = "") -> None:
        con.execute("INSERT INTO ops(batch_id, seq, kind, src, dst, size, hash) VALUES(?,?,?,?,?,?,?)",
                    (batch_id, seq, kind, src, dst, size, hsh))

    def finish_batch(self, batch_id: int, files: int, nbytes: int, status: str, note: str = "") -> None:
        with self.connect() as con:
            con.execute("UPDATE batches SET files=?, bytes=?, status=?, note=? WHERE id=?",
                        (files, nbytes, status, note, batch_id))

    def set_batch_status(self, batch_id: int, status: str, note: str | None = None) -> None:
        with self.connect() as con:
            if note is None:
                con.execute("UPDATE batches SET status=? WHERE id=?", (status, batch_id))
            else:
                con.execute("UPDATE batches SET status=?, note=? WHERE id=?", (status, note, batch_id))

    def list_batches(self, limit: int = 500) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM batches ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def batch_ops(self, batch_id: int) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM ops WHERE batch_id=? ORDER BY seq", (batch_id,)).fetchall()
        return [dict(r) for r in rows]

    def last_undoable_batch(self) -> dict | None:
        with self.connect() as con:
            r = con.execute("SELECT * FROM batches WHERE status IN ('hecho','parcial') AND files>0 "
                            "ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def mark_op_undone(self, con: sqlite3.Connection, op_id: int) -> None:
        con.execute("UPDATE ops SET undone=1 WHERE id=?", (op_id,))

    # -- reglas ----------------------------------------------------------------------
    def list_rules(self) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM rules ORDER BY artist COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]

    def rule_for(self, artist: str) -> dict | None:
        with self.connect() as con:
            r = con.execute("SELECT * FROM rules WHERE akey=?", (N.artist_key(artist),)).fetchone()
        return dict(r) if r else None

    def save_rule(self, artist: str, dest: str, mode: str = "move", include_collabs: bool = True,
                  auto_inbox: bool = True, rule_id: int | None = None) -> int:
        akey = N.artist_key(artist)
        with self.connect() as con:
            if rule_id:
                con.execute("DELETE FROM rules WHERE akey=? AND id<>?", (akey, rule_id))
                con.execute("UPDATE rules SET artist=?, akey=?, dest=?, mode=?, include_collabs=?, auto_inbox=? "
                            "WHERE id=?", (artist, akey, dest, mode, int(include_collabs), int(auto_inbox), rule_id))
                return rule_id
            cur = con.execute(
                "INSERT INTO rules(artist, akey, dest, mode, include_collabs, auto_inbox, created) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(akey) DO UPDATE SET artist=excluded.artist, dest=excluded.dest, mode=excluded.mode, "
                "include_collabs=excluded.include_collabs",
                (artist, akey, dest, mode, int(include_collabs), int(auto_inbox), time.time()))
            r = con.execute("SELECT id FROM rules WHERE akey=?", (akey,)).fetchone()
            return int(r["id"]) if r else int(cur.lastrowid)

    def touch_rule(self, artist: str) -> None:
        with self.connect() as con:
            con.execute("UPDATE rules SET last_run=? WHERE akey=?", (time.time(), N.artist_key(artist)))

    def delete_rule(self, rule_id: int) -> None:
        with self.connect() as con:
            con.execute("DELETE FROM rules WHERE id=?", (rule_id,))

    # -- alias ------------------------------------------------------------------------
    def list_aliases(self) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM aliases ORDER BY names COLLATE NOCASE").fetchall()
        return [{"id": r["id"], "names": [n.strip() for n in r["names"].split("=") if n.strip()]} for r in rows]

    def save_alias(self, names: list[str], alias_id: int | None = None) -> int:
        txt = " = ".join(n.strip() for n in names if n.strip())
        with self.connect() as con:
            if alias_id:
                con.execute("UPDATE aliases SET names=? WHERE id=?", (txt, alias_id))
                return alias_id
            return int(con.execute("INSERT INTO aliases(names) VALUES(?)", (txt,)).lastrowid)

    def delete_alias(self, alias_id: int) -> None:
        with self.connect() as con:
            con.execute("DELETE FROM aliases WHERE id=?", (alias_id,))

    def aliases_for(self, artist: str) -> list[str]:
        k = N.artist_key(artist)
        out: list[str] = []
        for g in self.list_aliases():
            if any(N.artist_key(n) == k for n in g["names"]):
                out.extend(n for n in g["names"] if N.artist_key(n) != k and n not in out)
        return out

    # -- meta ----------------------------------------------------------------------------
    def get_meta(self, key: str, default: str = "") -> str:
        with self.connect() as con:
            r = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as con:
            con.execute("INSERT INTO meta(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, value))
