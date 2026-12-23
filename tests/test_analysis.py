import numpy as np

from cajon.analysis import analyze_array, verdict

SR = 44100


def _noise(seconds=8.0, cutoff=None, seed=1):
    rnd = np.random.default_rng(seed)
    x = rnd.standard_normal(int(SR * seconds)).astype(np.float32) * 0.2
    if cutoff:
        X = np.fft.rfft(x)
        f = np.fft.rfftfreq(x.size, 1 / SR)
        X[f > cutoff] = 0
        x = np.fft.irfft(X, n=x.size).astype(np.float32)
    # dar algo de "música": más energía en graves como la música real
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(x.size, 1 / SR)
    X *= 1 / np.sqrt(1 + f / 2000)
    return np.fft.irfft(X, n=x.size).astype(np.float32)


def test_sin_perdida_autentico():
    a = analyze_array(_noise(), SR)
    assert a.cutoff_hz > 21000
    assert verdict(a, ".flac", 0).level == "bueno"


def test_flac_falso_desde_128():
    a = analyze_array(_noise(cutoff=16000), SR)
    assert 15000 < a.cutoff_hz < 16600 and a.cliff
    v = verdict(a, ".flac", 0)
    assert v.level == "malo"


def test_falso_320():
    a = analyze_array(_noise(cutoff=16000), SR)
    assert verdict(a, ".mp3", 320).level == "malo"


def test_320_bueno():
    a = analyze_array(_noise(cutoff=20000), SR)
    assert verdict(a, ".mp3", 320).level == "bueno"


def test_onda_y_espectrograma():
    a = analyze_array(_noise(seconds=20), SR)
    assert a.peaks_max.size > 1000 and a.spec.shape[1] == 2049
    assert abs(a.duration - 20) < 0.1


def test_silencio():
    a = analyze_array(np.zeros(SR * 3, dtype=np.float32), SR)
    assert verdict(a, ".mp3", 128).level == "info"
