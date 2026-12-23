import numpy as np
import pytest

from cajon import musicinfo as M

SR = 44100


def beat_track(bpm, seconds=40, every=1, seed=0):
    """Bombo cada 'every' tiempos + charles a corcheas, a un BPM exacto."""
    rnd = np.random.default_rng(seed)
    n = int(SR * seconds)
    x = np.zeros(n)
    period = 60 / bpm
    t = 0.0
    k = 0
    while t < seconds:
        s = int(t * SR)
        if k % every == 0:
            L = min(n - s, int(0.2 * SR))
            tt = np.arange(L) / SR
            x[s:s + L] += np.sin(2 * np.pi * (50 + 80 * np.exp(-tt * 40)) * tt) * np.exp(-tt * 18)
        h = int((t + period / 2) * SR)
        if h < n:
            L = min(n - h, int(0.04 * SR))
            x[h:h + L] += 0.2 * rnd.standard_normal(L) * np.exp(-np.arange(L) / SR * 90)
        t += period
        k += 1
    return x.astype(np.float32)


@pytest.mark.parametrize("bpm", [124.0, 128.0, 140.0, 174.0, 96.0])
def test_bpm(bpm):
    got, conf = M.estimate_bpm(beat_track(bpm), SR)
    assert abs(got - bpm) < 0.3, got


def test_halftime_dubstep_se_lee_como_140():
    got, _ = M.estimate_bpm(beat_track(140, every=2), SR)  # bombo cada 2 tiempos
    assert abs(got - 140) < 0.5, got


def _chords(seq, seconds_each=2.0, reps=6):
    t = np.arange(int(SR * seconds_each)) / SR
    out = []
    for _ in range(reps):
        for notes in seq:
            s = np.zeros_like(t)
            for midi in notes:
                f = 440 * 2 ** ((midi - 69) / 12)
                for h in (1, 2, 3):
                    s += np.sin(2 * np.pi * f * h * t) / h
            out.append(s * np.exp(-t * 0.5))
    return np.concatenate(out).astype(np.float32) * 0.1


def test_tonalidad_la_menor():
    # Am – Dm – E – Am (armónica): La menor = 8A
    x = _chords([[57, 60, 64], [62, 65, 69], [64, 68, 71], [57, 60, 64, 45]])
    t, minor, _ = M.estimate_key(x, SR)
    assert M.camelot(t, minor) == "8A", (M.key_name(t, minor))


def test_tonalidad_sol_mayor():
    # G – C – D – G: Sol mayor = 9B
    x = _chords([[55, 59, 62, 43], [60, 64, 67], [62, 66, 69], [55, 59, 62, 43]])
    t, minor, _ = M.estimate_key(x, SR)
    assert M.camelot(t, minor) == "9B", (M.key_name(t, minor))


def test_camelot_y_compatibles():
    assert M.camelot(9, True) == "8A"     # Am
    assert M.camelot(0, False) == "8B"    # C
    assert M.camelot(4, False) == "12B"   # E
    assert M.camelot(8, True) == "1A"     # Abm
    assert M.parse_camelot("8A") == (9, True)
    assert M.compatible("12A") == ["12A", "11A", "1A", "12B"]
    assert M.open_key("8A") == "1m"
