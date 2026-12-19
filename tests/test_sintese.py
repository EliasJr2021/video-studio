import numpy as np
import pytest

from studio import sintese


@pytest.mark.parametrize("nome", list(sintese.EFEITOS))
def test_effects_are_valid(nome):
    fn, kw, _ = sintese.EFEITOS[nome]
    x = fn(**kw)
    assert x.ndim == 1 and np.isfinite(x).all()
    pico = float(np.max(np.abs(x)))
    assert 0.3 <= pico <= 0.8                              # não estoura e não é silêncio
    assert 0.03 <= len(x) / sintese.SR <= 5
    assert np.array_equal(x, fn(**kw))                     # determinístico


@pytest.mark.parametrize("tipo", ["sombrio", "claro"])
def test_beds_are_stereo_and_faded(tipo):
    x = sintese.camada(tipo, dur=8.0)
    assert x.shape == (8 * sintese.SR, 2) and np.isfinite(x).all()
    assert float(np.max(np.abs(x))) <= 0.55
    assert abs(float(x[0, 0])) < 0.01 and abs(float(x[-1, 0])) < 0.01   # fades nas pontas


def test_save_wav_roundtrip(tmp_path):
    import wave
    p = tmp_path / "a.wav"
    sintese.salvar_wav(p, sintese.tick())
    with wave.open(str(p)) as w:
        assert w.getframerate() == sintese.SR and w.getnchannels() == 1 and w.getnframes() > 100
    sintese.salvar_wav(tmp_path / "b.wav", sintese.camada("claro", dur=2.0))
    with wave.open(str(tmp_path / "b.wav")) as w:
        assert w.getnchannels() == 2
