"""«Editar propiedades»: la ventana de información de una canción (como el «Obtener información» de iTunes 7).

Tres pestañas: Resumen (datos del archivo y del análisis), Información (etiquetas) y Carátula (arrastrar, pegar,
elegir o quitar la imagen). Con varias canciones a la vez solo se escriben los campos que cambies.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QIntValidator, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import songinfo as SI
from . import fonts, icons, theme, util
from .widgets import AquaDialog, primary

IMAGE_FILTER = "Imágenes (*.jpg *.jpeg *.png *.webp *.bmp *.gif)"


def cover_pixmap(data: bytes | None) -> QPixmap | None:
    if not data:
        return None
    pm = QPixmap()
    return pm if pm.loadFromData(data) else None


# ---------------------------------------------------------------------------
# Piezas
# ---------------------------------------------------------------------------
class Segmented(QWidget):
    """Control segmentado Aqua (los botones unidos de las pestañas de Mac OS X)."""
    changed = Signal(int)

    def __init__(self, labels: list[str], parent=None):
        super().__init__(parent)
        self.labels = labels
        self.current = 0
        self._down = -1
        self.setFixedHeight(24)
        self.setFont(fonts.ui_font(12))
        fm = self.fontMetrics()
        self.widths = [max(96, fm.horizontalAdvance(t) + 34) for t in labels]
        self.setFixedWidth(sum(self.widths) + 2)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def set_current(self, i: int, emit: bool = True) -> None:
        if i != self.current:
            self.current = i
            self.update()
            if emit:
                self.changed.emit(i)

    def _at(self, x: float) -> int:
        acc = 1
        for i, w in enumerate(self.widths):
            if x < acc + w:
                return i
            acc += w
        return len(self.widths) - 1

    def mousePressEvent(self, e):
        self._down = self._at(e.position().x())
        self.update()

    def mouseReleaseEvent(self, e):
        i, self._down = self._down, -1
        if i >= 0 and i == self._at(e.position().x()):
            self.set_current(i)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 2)
        path = QPainterPath()
        path.addRoundedRect(r, 5, 5)
        p.setPen(QPen(QColor(255, 255, 255, 160), 1))
        p.drawRoundedRect(r.translated(0, 1), 5, 5)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        for at, c in zip((0, 0.48, 0.5, 1), theme.GRAY[:3] + (theme.GRAY[4],)):
            g.setColorAt(at, QColor(c))
        p.fillPath(path, g)
        x = 1.0
        for i, (w, t) in enumerate(zip(self.widths, self.labels)):
            seg = QRectF(x, r.top(), w, r.height())
            if i == self.current or i == self._down:
                p.save()
                p.setClipPath(path)
                p.fillRect(seg, theme.gel_gradient(seg, theme.current["gel_p"] if i == self._down else None))
                p.restore()
            if i:
                p.setPen(QPen(QColor("#8C8C8C"), 1))
                p.drawLine(QPointF(x, r.top() + 1), QPointF(x, r.bottom() - 1))
            sel = i == self.current
            p.setPen(QColor(0, 40, 110, 70) if sel else QColor(255, 255, 255, 200))
            p.drawText(seg.translated(0, -1 if sel else 1), Qt.AlignmentFlag.AlignCenter, t)
            p.setPen(QColor("#FFFFFF") if sel else QColor("#1E1E1E"))
            p.drawText(seg, Qt.AlignmentFlag.AlignCenter, t)
            x += w
        p.setPen(QPen(QColor("#6F6F6F"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class CoverWell(QWidget):
    """La carátula: se ve grande, admite arrastrar una imagen encima y doble clic para elegir archivo."""
    dropped = Signal(bytes)
    clicked = Signal()

    def __init__(self, size: int, parent=None, accept_drops: bool = True, placeholder: str = ""):
        super().__init__(parent)
        self.side = size
        self.pm: QPixmap | None = None
        self.note = placeholder
        self._hover = False
        self.setFixedSize(size + 8, size + 8)
        self.setAcceptDrops(accept_drops)

    def set_image(self, data: bytes | None, note: str = "") -> None:
        self.pm = cover_pixmap(data)
        self.note = note or ""
        self.update()

    def mouseDoubleClickEvent(self, e):
        self.clicked.emit()

    def mouseReleaseEvent(self, e):
        if not self.acceptDrops():
            self.clicked.emit()

    # arrastrar una imagen (archivo, o imagen copiada desde el navegador)
    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasImage() or any(u.isLocalFile() and u.toLocalFile().lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")) for u in md.urls()):
            self._hover = True
            self.update()
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._hover = False
        self.update()

    def dropEvent(self, e):
        self._hover = False
        self.update()
        md = e.mimeData()
        data = b""
        for u in md.urls():
            if u.isLocalFile():
                try:
                    with open(u.toLocalFile(), "rb") as fh:
                        data = fh.read()
                    break
                except OSError:
                    pass
        if not data and md.hasImage():
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            md.imageData().save(buf, "PNG")
            data = bytes(ba)
        if data:
            e.acceptProposedAction()
            self.dropped.emit(data)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(4, 3, self.side, self.side)
        # sombra suave
        for i, a in enumerate((26, 16, 9)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(r.adjusted(-i - 0.5, -i + 1, i + 0.5, i + 1.5), 3 + i, 3 + i)
        if self.pm is not None:
            src = QRectF(self.pm.rect())
            # recorte cuadrado centrado (las carátulas no siempre son cuadradas)
            s = min(src.width(), src.height())
            src = QRectF(src.center().x() - s / 2, src.center().y() - s / 2, s, s)
            p.drawPixmap(r, self.pm, src)
            # brillo de cristal arriba
            gl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.5))
            gl.setColorAt(0, QColor(255, 255, 255, 46))
            gl.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(r.left(), r.top(), r.width(), r.height() * 0.5), gl)
        else:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, QColor("#F4F4F4"))
            g.setColorAt(1, QColor("#D8D8D8"))
            p.fillRect(r, g)
            ic = icons.pixmap("note", int(min(64, self.side * 0.45)), 2)
            isz = ic.width() / ic.devicePixelRatio()
            p.setOpacity(0.35)
            p.drawPixmap(QPointF(r.center().x() - isz / 2, r.center().y() - isz / 2 - (10 if self.side > 120 else 0)),
                         ic)
            p.setOpacity(1)
            if self.side > 120 and self.note:
                p.setFont(fonts.ui_font(12))
                p.setPen(QColor("#7A7A7A"))
                p.drawText(r.adjusted(14, r.height() * 0.62, -14, -8),
                           Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                           self.note)
        if self.pm is not None and self.note and self.side > 120:
            band = QRectF(r.left(), r.bottom() - 26, r.width(), 26)
            p.fillRect(band, QColor(0, 0, 0, 120))
            p.setFont(fonts.ui_font(11))
            p.setPen(QColor("#FFFFFF"))
            p.drawText(band, Qt.AlignmentFlag.AlignCenter, self.note)
        p.setPen(QPen(QColor("#3D8EE9") if self._hover else QColor(0, 0, 0, 90), 3 if self._hover else 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        p.end()


# ---------------------------------------------------------------------------
# La ventana
# ---------------------------------------------------------------------------
class InfoDialog(AquaDialog):
    PAGES = ("summary", "info", "cover")

    def __init__(self, app, paths: list[str], siblings: list[str] | None = None, page: str = "info"):
        super().__init__("Propiedades", app)
        self.app = app
        self.siblings = siblings or []
        self.paths: list[str] = []
        self.data: list[dict] = []
        self.initial: dict[str, str] = {}
        self.cover_action: str | tuple[str, bytes] = "keep"
        self.saving = False
        self.setFixedWidth(600)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        # cabecera: miniatura + título + datos técnicos
        head = QHBoxLayout()
        head.setSpacing(12)
        self.thumb = CoverWell(64, accept_drops=False)
        self.thumb.setToolTip("Carátula (clic para cambiarla)")
        self.thumb.clicked.connect(lambda: self.seg.set_current(2))
        head.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.h_title = QLabel("")
        self.h_title.setFont(fonts.ui_font(16, QFont.Weight.DemiBold))
        self.h_sub = QLabel("")
        self.h_sub.setFont(fonts.ui_font(13))
        self.h_tech = QLabel("")
        self.h_tech.setObjectName("Muted")
        for w in (self.h_title, self.h_sub, self.h_tech):
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            col.addWidget(w)
        col.addStretch(1)
        head.addLayout(col, 1)
        lay.addLayout(head)

        segrow = QHBoxLayout()
        segrow.addStretch(1)
        self.seg = Segmented(["Resumen", "Información", "Carátula"])
        segrow.addWidget(self.seg)
        segrow.addStretch(1)
        lay.addLayout(segrow)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._summary_page())
        self.stack.addWidget(self._info_page())
        self.stack.addWidget(self._cover_page())
        self.seg.changed.connect(self._switch)
        lay.addWidget(self.stack, 1)

        self.warn = QLabel("")
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color: #9A5B00;")
        self.warn.hide()
        lay.addWidget(self.warn)

        row = QHBoxLayout()
        self.b_prev = QPushButton("Anterior")
        self.b_next = QPushButton("Siguiente")
        self.b_prev.setToolTip("Guarda y pasa a la canción de arriba en la lista")
        self.b_next.setToolTip("Guarda y pasa a la canción de abajo en la lista")
        self.b_prev.clicked.connect(lambda: self._step(-1))
        self.b_next.clicked.connect(lambda: self._step(1))
        row.addWidget(self.b_prev)
        row.addWidget(self.b_next)
        row.addStretch(1)
        self.b_cancel = QPushButton("Cancelar")
        self.b_cancel.clicked.connect(self.reject)
        self.b_ok = primary(QPushButton("Guardar"))
        self.b_ok.setDefault(True)
        self.b_ok.clicked.connect(lambda: self._save(close=True))
        row.addWidget(self.b_cancel)
        row.addWidget(self.b_ok)
        lay.addLayout(row)
        QShortcut(QKeySequence("Ctrl+V"), self.stack.widget(2), activated=self._paste,
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)

        self.load(paths)
        self.seg.set_current(self.PAGES.index(page) if page in self.PAGES else 1, emit=False)
        self.stack.setCurrentIndex(self.seg.current)

    # ------------------------------------------------------------------ páginas
    def _grid(self) -> QGridLayout:
        g = QGridLayout()
        g.setContentsMargins(4, 8, 4, 4)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(7)
        return g

    @staticmethod
    def _label(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lab.setStyleSheet("color: #3A3A3A;")
        return lab

    def _summary_page(self) -> QWidget:
        w = QWidget()
        g = self._grid()
        w.setLayout(g)
        self.sum_vals: dict[str, QLabel] = {}
        rows = [("kind", "Formato"), ("length", "Duración"), ("bitrate", "Tasa de bits"), ("sr", "Muestreo"),
                ("size", "Tamaño"), ("mtime", "Modificado"), ("quality", "Calidad real"), ("bpm", "BPM analizado"),
                ("key", "Tono analizado"), ("energy", "Energía"), ("path", "Ubicación")]
        for i, (k, lab) in enumerate(rows):
            g.addWidget(self._label(lab), i, 0)
            v = QLabel("")
            v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.setWordWrap(k == "path")
            g.addWidget(v, i, 1)
            self.sum_vals[k] = v
        self.b_reveal = QPushButton("Mostrar en el Explorador")
        self.b_reveal.clicked.connect(lambda: self.paths and util.reveal(self.paths[0]))
        g.addWidget(self.b_reveal, len(rows), 1, Qt.AlignmentFlag.AlignLeft)
        g.setColumnStretch(1, 1)
        g.setRowStretch(len(rows) + 1, 1)
        return w

    def _info_page(self) -> QWidget:
        w = QWidget()
        g = self._grid()
        w.setLayout(g)
        self.edits: dict[str, QLineEdit] = {}
        r = 0
        for k in ("title", "artist", "albumartist", "album", "composer"):
            g.addWidget(self._label(dict(SI.FIELDS)[k]), r, 0)
            e = QLineEdit()
            g.addWidget(e, r, 1, 1, 5)
            self.edits[k] = e
            r += 1
        # género (con los de tu biblioteca) y año
        g.addWidget(self._label("Género"), r, 0)
        self.genre = QComboBox()
        self.genre.setEditable(True)
        self.genre.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        genres = sorted({t.genre for t in (self.app.catalog.audio if self.app.catalog else []) if t.genre},
                        key=str.lower)
        self.genre.addItems(genres[:400])
        self.edits["genre"] = self.genre.lineEdit()
        g.addWidget(self.genre, r, 1, 1, 3)
        g.addWidget(self._label("Año"), r, 4)
        self.edits["year"] = QLineEdit()
        self.edits["year"].setValidator(QIntValidator(0, 9999, self))
        self.edits["year"].setFixedWidth(64)
        g.addWidget(self.edits["year"], r, 5)
        r += 1
        # pista y disco: «3 de 12»
        self.pairs: dict[str, tuple[QLineEdit, QLineEdit]] = {}
        for k, c0 in (("track", 0), ("disc", 3)):
            g.addWidget(self._label(dict(SI.FIELDS)[k]), r, c0 if c0 == 0 else 3)
            box = QHBoxLayout()
            box.setSpacing(4)
            a, b = QLineEdit(), QLineEdit()
            for x in (a, b):
                x.setValidator(QIntValidator(0, 999, self))
                x.setFixedWidth(46)
            box.addWidget(a)
            box.addWidget(QLabel("de"))
            box.addWidget(b)
            box.addStretch(1)
            g.addLayout(box, r, 1 if c0 == 0 else 4, 1, 2 if c0 == 0 else 2)
            self.pairs[k] = (a, b)
        r += 1
        g.addWidget(self._label("BPM"), r, 0)
        self.edits["bpm"] = QLineEdit()
        self.edits["bpm"].setFixedWidth(90)
        g.addWidget(self.edits["bpm"], r, 1)
        g.addWidget(self._label("Tono"), r, 3)
        self.edits["key"] = QLineEdit()
        self.edits["key"].setFixedWidth(90)
        self.edits["key"].setToolTip("Como quieras: 8A, Am, F#m, La menor…")
        g.addWidget(self.edits["key"], r, 4)
        r += 1
        g.addWidget(self._label("Sello"), r, 0)
        self.edits["label"] = QLineEdit()
        g.addWidget(self.edits["label"], r, 1, 1, 2)
        g.addWidget(self._label("Nº de catálogo"), r, 3)
        self.edits["catalog"] = QLineEdit()
        g.addWidget(self.edits["catalog"], r, 4, 1, 2)
        r += 1
        lab = self._label("Comentarios")
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        g.addWidget(lab, r, 0)
        self.comment = QPlainTextEdit()
        self.comment.setFixedHeight(58)
        self.comment.setTabChangesFocus(True)
        g.addWidget(self.comment, r, 1, 1, 5)
        r += 1
        g.setColumnStretch(2, 1)
        g.setColumnStretch(5, 1)
        g.setRowStretch(r, 1)
        return w

    def _cover_page(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(4, 10, 4, 4)
        lay.setSpacing(16)
        self.well = CoverWell(250, placeholder="Arrastra aquí una imagen, pégala con Ctrl+V o pulsa «Elegir…»")
        self.well.dropped.connect(self._set_cover_bytes)
        self.well.clicked.connect(self._choose)
        lay.addWidget(self.well, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.cover_info = QLabel("")
        self.cover_info.setWordWrap(True)
        col.addWidget(self.cover_info)
        col.addSpacing(6)
        b_pick = QPushButton("Elegir imagen…")
        b_pick.clicked.connect(self._choose)
        b_paste = QPushButton("Pegar")
        b_paste.setToolTip("Pega una imagen copiada (Ctrl+V), por ejemplo desde Discogs o Bandcamp")
        b_paste.clicked.connect(self._paste)
        self.b_remove = QPushButton("Quitar carátula")
        self.b_remove.clicked.connect(self._remove_cover)
        self.b_export = QPushButton("Guardar imagen como…")
        self.b_export.clicked.connect(self._export_cover)
        for b in (b_pick, b_paste, self.b_remove, self.b_export):
            col.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        col.addSpacing(8)
        tip = QLabel("Se guarda dentro del archivo como JPEG de hasta "
                     f"{SI.MAX_COVER} × {SI.MAX_COVER} px: así la ven Rekordbox, Serato, los CDJ y el móvil.")
        tip.setWordWrap(True)
        tip.setObjectName("Muted")
        col.addWidget(tip)
        col.addStretch(1)
        lay.addLayout(col, 1)
        return w

    def _switch(self, i: int) -> None:
        from . import motion
        motion.crossfade(self.stack, lambda: self.stack.setCurrentIndex(i), ms=200, slide=10)

    # ------------------------------------------------------------------ cargar
    def load(self, paths: list[str]) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            data = [SI.read(p) for p in paths]
        finally:
            QApplication.restoreOverrideCursor()
        ok = [(p, d) for p, d in zip(paths, data) if d["_editable"]]
        bad = [(p, d) for p, d in zip(paths, data) if not d["_editable"]]
        self.paths = [p for p, _ in ok]
        self.data = [d for _, d in ok]
        self.cover_action = "keep"
        multi = len(self.paths) > 1
        if bad:
            names = ", ".join(os.path.basename(p) for p, _ in bad[:3]) + ("…" if len(bad) > 3 else "")
            self.warn.setText(f"No se pueden editar {util.plural(len(bad), 'archivo', 'archivos')} ({names}): "
                              f"{bad[0][1]['_error'] or 'formato no compatible'}.")
            self.warn.show()
        else:
            self.warn.hide()
        if not self.paths:  # nada editable: solo mirar
            self.paths, self.data = [p for p, _ in bad], [d for _, d in bad]
        editable = bool(ok)
        # valores comunes (los que difieren se quedan vacíos con «Varios»)
        self.initial = {}
        for k in SI.NAMES:
            vals = {d[k] for d in self.data}
            self.initial[k] = vals.pop() if len(vals) == 1 else ""
            mixed = len({d[k] for d in self.data}) > 1
            if k == "comment":
                self.comment.setPlainText(self.initial[k])
                self.comment.setPlaceholderText("Varios" if mixed else "")
            elif k in self.pairs:
                a, b = (self.initial[k].split("/") + [""])[:2]
                ea, eb = self.pairs[k]
                ea.setText(a.strip())
                eb.setText(b.strip())
                ea.setPlaceholderText("Varios" if mixed else "")
                eb.setPlaceholderText("")
                ea.setEnabled(editable and not multi)  # el nº de pista es de cada canción
                eb.setEnabled(editable)
            else:
                e = self.edits[k]
                e.setText(self.initial[k])
                e.setPlaceholderText("Varios" if mixed else "")
                e.setEnabled(editable and not (multi and k == "title"))
            if k in self.pairs:
                a, b = (self.initial[k].split("/") + [""])[:2]
                self.initial[k] = self._pair_text(a.strip(), b.strip())
        self.comment.setEnabled(editable)
        self.genre.setEnabled(editable)
        self._fill_analysis_hints()
        self._fill_header()
        self._fill_summary()
        self._fill_cover()
        self.b_ok.setEnabled(editable)
        self.seg.setEnabled(True)
        has_nav = not multi and len(self.siblings) > 1 and self.paths[0] in self.siblings
        self.b_prev.setVisible(has_nav)
        self.b_next.setVisible(has_nav)
        if has_nav:
            i = self.siblings.index(self.paths[0])
            self.b_prev.setEnabled(i > 0)
            self.b_next.setEnabled(i < len(self.siblings) - 1)
        self.strip.title = (self.data[0]["title"] or os.path.basename(self.paths[0])) if not multi else \
            f"Propiedades de {len(self.paths)} canciones"
        self.strip.update()

    @staticmethod
    def _pair_text(a: str, b: str) -> str:
        return f"{a}/{b}" if a and b else a or (f"/{b}" if b else "")

    def _quality_row(self, path: str) -> dict:
        with self.app.db.connect() as con:
            r = con.execute("SELECT * FROM quality WHERE path=?", (path,)).fetchone()
        return dict(r) if r is not None else {}

    def _fill_analysis_hints(self) -> None:
        """Si la etiqueta de BPM o tono está vacía, se ve en gris lo que calculó Cajón."""
        if len(self.paths) != 1:
            return
        q = self._quality_row(self.paths[0])
        if not self.edits["bpm"].text() and q.get("bpm"):
            self.edits["bpm"].setPlaceholderText(f"{q['bpm']:.0f} (analizado)")
        if not self.edits["key"].text() and q.get("camelot"):
            self.edits["key"].setPlaceholderText(f"{q['camelot']} (analizado)")
        self._q = q

    def _fill_header(self) -> None:
        d = self.data[0]
        p = self.paths[0]
        if len(self.paths) == 1:
            self.h_title.setText(d["title"] or os.path.splitext(os.path.basename(p))[0])
            self.h_sub.setText(" — ".join(x for x in (d["artist"], d["album"]) if x) or "Sin artista ni álbum")
            f = SI.file_facts(p)
            bits = [os.path.splitext(p)[1].lstrip(".").upper()]
            if f.get("bitrate"):
                bits.append(f"{f['bitrate']} kbps")
            if f.get("length"):
                bits.append(util.duration(f["length"]))
            if f.get("size"):
                bits.append(util.size(f["size"]))
            self.h_tech.setText(" · ".join(bits))
            self._facts = f
        else:
            self.h_title.setText(util.plural(len(self.paths), "canción", "canciones"))
            artists = {x["artist"] for x in self.data if x["artist"]}
            self.h_sub.setText(artists.pop() if len(artists) == 1 else
                               f"{len(artists)} artistas" if artists else "Sin artista")
            self.h_tech.setText("Solo se cambian los campos que toques; los que dicen «Varios» se dejan como están.")
            self._facts = {}
        self.thumb.set_image(self._shown_cover())

    def _fill_summary(self) -> None:
        single = len(self.paths) == 1
        self.stack.widget(0).setEnabled(single)
        for v in self.sum_vals.values():
            v.setText("")
        self.b_reveal.setVisible(single)
        if not single:
            self.sum_vals["kind"].setText(f"{util.plural(len(self.paths), 'canción', 'canciones')} seleccionadas")
            return
        p, f, q = self.paths[0], self._facts, getattr(self, "_q", {})
        ext = os.path.splitext(p)[1].lstrip(".").upper()
        kind = ext + (f" ({f['codec']})" if f.get("codec") and f["codec"].upper() != ext else "")
        sv = self.sum_vals
        sv["kind"].setText(kind)
        sv["length"].setText(util.duration(f["length"]) if f.get("length") else "—")
        sv["bitrate"].setText((f"{f['bitrate']} kbps" + (" VBR" if f.get("vbr") else "")) if f.get("bitrate") else "—")
        sr = f"{f['sr'] / 1000:g} kHz".replace(".", ",") if f.get("sr") else "—"
        if f.get("bits"):
            sr += f" · {f['bits']} bits"
        if f.get("channels"):
            sr += " · " + {1: "mono", 2: "estéreo"}.get(f["channels"], f"{f['channels']} canales")
        sv["sr"].setText(sr)
        sv["size"].setText(util.size(f["size"]) if f.get("size") else "—")
        sv["mtime"].setText(util.when(f["mtime"]) if f.get("mtime") else "—")
        sv["quality"].setText(q.get("title") or "Sin analizar (Herramientas → Calidad)")
        sv["bpm"].setText(f"{q['bpm']:.1f}".replace(".", ",") if q.get("bpm") else "—")
        sv["key"].setText(f"{q['camelot']} · {q.get('keyname') or ''}".strip(" ·") if q.get("camelot") else "—")
        sv["energy"].setText(f"{q['energy']} de 10" if q.get("energy") else "—")
        sv["path"].setText(p)

    def _shown_cover(self) -> bytes | None:
        if self.cover_action == "remove":
            return None
        if isinstance(self.cover_action, tuple):
            return self.cover_action[1]
        c = self.data[0].get("_cover") if self.data else None
        return c[1] if c else None

    def _covers_differ(self) -> bool:
        return len({(d.get("_cover") or (None, b""))[1] for d in self.data}) > 1

    def _fill_cover(self) -> None:
        data = self._shown_cover()
        note = ""
        if self.cover_action == "keep" and len(self.paths) > 1 and self._covers_differ():
            note = "Varias carátulas distintas"
        self.well.set_image(data, note if data else
                            ("Varias carátulas: si eliges una, se pone en todas" if note else
                             "Arrastra aquí una imagen, pégala con Ctrl+V o pulsa «Elegir…»"))
        self.thumb.set_image(data)
        if data:
            pm = cover_pixmap(data)
            kind = "PNG" if data[:4] == b"\x89PNG" else "JPEG"
            txt = f"{pm.width()} × {pm.height()} px · {kind} · {util.size(len(data))}" if pm else ""
            if isinstance(self.cover_action, tuple):
                txt = "Nueva carátula (se guardará al pulsar Guardar)\n" + txt
            self.cover_info.setText(txt)
        else:
            self.cover_info.setText("Se quitará al guardar." if self.cover_action == "remove" else "Sin carátula.")
        self.b_remove.setEnabled(bool(data) or (len(self.paths) > 1 and self._covers_differ()))
        self.b_export.setEnabled(bool(data))

    # ------------------------------------------------------------------ carátula
    def _set_cover_bytes(self, data: bytes) -> None:
        try:
            self.cover_action = SI.prepare_cover(data)
        except ValueError as e:
            self.cover_info.setText(f"No se pudo usar esa imagen: {e}.")
            return
        self._fill_cover()
        from . import motion
        motion.fade_in(self.well, 260)

    def _choose(self) -> None:
        start = os.path.dirname(self.paths[0]) if self.paths else ""
        fn, _ = QFileDialog.getOpenFileName(self, "Elegir carátula", start, IMAGE_FILTER)
        if fn:
            try:
                with open(fn, "rb") as fh:
                    self._set_cover_bytes(fh.read())
            except OSError as e:
                self.cover_info.setText(f"No se pudo leer la imagen: {e}")

    def _paste(self) -> None:
        cb = QApplication.clipboard()
        md = cb.mimeData()
        img = cb.image()
        data = b""
        if not img.isNull():
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, "PNG")
            data = bytes(ba)
        elif md is not None:
            for u in md.urls():
                if u.isLocalFile():
                    try:
                        with open(u.toLocalFile(), "rb") as fh:
                            data = fh.read()
                        break
                    except OSError:
                        pass
        if data:
            self.seg.set_current(2)
            self._set_cover_bytes(data)
        else:
            self.cover_info.setText("En el portapapeles no hay ninguna imagen.")

    def _remove_cover(self) -> None:
        self.cover_action = "remove"
        self._fill_cover()

    def _export_cover(self) -> None:
        data = self._shown_cover()
        if not data:
            return
        ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
        base = os.path.splitext(self.paths[0])[0] + " (carátula)" + ext
        fn, _ = QFileDialog.getSaveFileName(self, "Guardar carátula", base, f"Imagen (*{ext})")
        if fn:
            with open(fn, "wb") as fh:
                fh.write(data)

    # ------------------------------------------------------------------ guardar
    def current_values(self) -> dict[str, str]:
        out = {}
        for k in SI.NAMES:
            if k == "comment":
                out[k] = self.comment.toPlainText().strip()
            elif k in self.pairs:
                a, b = self.pairs[k]
                out[k] = self._pair_text(a.text().strip(), b.text().strip())
            else:
                out[k] = self.edits[k].text().strip()
        return out

    def changes(self) -> dict[str, str]:
        cur = self.current_values()
        multi = len(self.paths) > 1
        out = {}
        for k, v in cur.items():
            if v == self.initial.get(k, ""):
                continue
            if multi and k in self.pairs:
                # con varias, solo el total («de 12») se puede cambiar: cada una conserva su número
                continue
            out[k] = v
        return out

    def dirty(self) -> bool:
        return bool(self.changes()) or self.cover_action != "keep"

    def _save(self, close: bool, then=None) -> None:
        if self.saving:
            return
        values = self.changes()
        if not values and self.cover_action == "keep":
            if close:
                self.accept()
            elif then:
                then()
            return
        if len(self.paths) > 1:
            # con varias, el total («de 12») se aplica a todas y cada una conserva su número de pista
            for k, v in self.current_values().items():
                if k in self.pairs and v.partition("/")[2] != self.initial.get(k, "").partition("/")[2]:
                    values[f"{k}_total"] = v.partition("/")[2]
        self.saving = True
        self.setEnabled(False)

        def finished(res):
            self.saving = False
            self.setEnabled(True)
            if res is None or not res.errors:
                if close:
                    self.accept()
                elif then:
                    then()
                return
            names = "\n".join(f"• {os.path.basename(p)}: {m}" for p, m in res.errors[:8])
            self.warn.setText(f"No se pudo guardar en {util.plural(len(res.errors), 'archivo', 'archivos')}:\n{names}")
            self.warn.show()
        self.app.save_properties(self.paths, values, self.cover_action, finished)

    def _step(self, d: int) -> None:
        if not self.siblings or not self.paths:
            return
        i = self.siblings.index(self.paths[0]) + d
        if not 0 <= i < len(self.siblings):
            return
        nxt = self.siblings[i]

        def go():
            self.load([nxt])
            from . import motion
            motion.fade_in(self.stack, 180)
        self._save(close=False, then=go)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.comment.hasFocus():
            self._save(close=True)
            return
        super().keyPressEvent(e)

    def sizeHint(self) -> QSize:
        return QSize(600, 560)
