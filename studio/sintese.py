"""Efeitos sonoros e camadas de ambiente gerados por código (síntese clássica, sem IA e sem material de terceiros).
Como são obras originais do projeto, não há risco de direitos autorais nem de reclamação por Content ID."""
import wave
from pathlib import Path

import numpy as np
from scipy import signal

SR = 44100


def _rng(seed: int):
    return np.random.default_rng(seed)


def _filt(x, fc, kind="low", order=4):
    sos = signal.butter(order, fc, btype=kind, fs=SR, output="sos")
    return signal.sosfilt(sos, x)


def _t(n):
    return np.arange(n) / SR


def _norm(x, peak=0.7):
    m = float(np.max(np.abs(x))) or 1.0
    return (x / m * peak).astype(np.float32)


def _fade(x, ent=0.01, sai=0.05):
    n = len(x)
    a, b = max(1, int(ent * SR)), max(1, int(sai * SR))
    x = x.copy()
    x[:a] *= np.linspace(0, 1, a)
    x[-b:] *= np.linspace(1, 0, b)
    return x


def whoosh(dur=0.9, seed=1):
    n = int(dur * SR)
    ruido = _rng(seed).standard_normal(n)
    grave, medio, agudo = _filt(ruido, 400), _filt(ruido, 2500), _filt(ruido, 9000)
    k = np.linspace(0, 1, n)
    mix = grave * np.clip(1 - 2 * k, 0, 1) + medio * (1 - np.abs(2 * k - 1)) + agudo * np.clip(2 * k - 1, 0, 1)
    return _norm(_fade(mix * np.sin(np.pi * k) ** 2, 0.02, 0.1))


def impacto(dur=1.2, seed=2, grave=True):
    n = int(dur * SR)
    t = _t(n)
    f0 = 35.0 if grave else 70.0
    freq = f0 + (45.0 if grave else 60.0) * np.exp(-t / 0.08)
    corpo = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t / (0.35 if grave else 0.18))
    ruido = _filt(_rng(seed).standard_normal(n), 300 if grave else 900) * np.exp(-t / 0.12) * 0.5
    return _norm(_fade(corpo + ruido, 0.002, 0.15))


def tick(dur=0.06, seed=3):
    n = int(dur * SR)
    return _norm(_fade(_filt(_rng(seed).standard_normal(n), 2000, "high") * np.exp(-_t(n) / 0.008), 0.0005, 0.01), 0.5)


def pop(dur=0.15):
    n = int(dur * SR)
    t = _t(n)
    freq = 250 + 450 * np.exp(-t / 0.02)
    return _norm(_fade(np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t / 0.04), 0.001, 0.03), 0.5)


def riser(dur=2.5, seed=4):
    n = int(dur * SR)
    t = _t(n)
    k = t / dur
    ruido = _filt(_rng(seed).standard_normal(n), 6000) * k ** 2
    varre = np.sin(2 * np.pi * np.cumsum(150 + 1650 * k ** 2) / SR) * k ** 2 * 0.5
    return _norm(_fade(ruido + varre, 0.05, 0.04))


def swell(dur=3.0, seed=5):
    n = int(dur * SR)
    t = _t(n)
    k = t / dur
    acorde = sum(np.sin(2 * np.pi * f * t) for f in (110, 165, 220)) / 3
    env = np.minimum(k / 0.7, 1.0) ** 2 * np.clip((1 - k) / 0.3, 0, 1)
    return _norm(_fade((acorde + 0.3 * _filt(_rng(seed).standard_normal(n), 1500)) * env, 0.05, 0.1))


def sino(dur=1.6):
    n = int(dur * SR)
    t = _t(n)
    parciais = [(880, 1.0, 0.9), (1760 * 1.002, 0.5, 0.6), (2640 * 0.998, 0.3, 0.4), (4180, 0.15, 0.25)]
    x = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t / d) for f, a, d in parciais)
    return _norm(_fade(x, 0.002, 0.2), 0.6)


def camada(tipo="sombrio", dur=90.0):
    """Camada de ambiente estéreo (com fade nas pontas; tocar sempre em volume baixo sob a voz)."""
    n = int(dur * SR)
    t = _t(n)
    if tipo == "sombrio":
        freqs, amps, corte, lfo_hz = [55.0, 55.4, 82.4, 110.3, 164.8], [1.0, 0.8, 0.5, 0.35, 0.2], 600, 0.07
    else:
        freqs, amps, corte, lfo_hz = [220.0, 277.2, 329.6, 440.0, 554.4], [0.8, 0.6, 0.5, 0.35, 0.2], 3000, 0.05
    lfo = 0.65 + 0.35 * np.sin(2 * np.pi * lfo_hz * t)
    canais = []
    for fase in (0.0, 0.9):
        x = sum(a * np.sin(2 * np.pi * f * t + fase + 0.3 * np.sin(2 * np.pi * 0.11 * t + i))
                for i, (f, a) in enumerate(zip(freqs, amps)))
        x = _filt(x * lfo, corte)
        canais.append(x)
    est = np.stack(canais, axis=1)
    est = est / (np.max(np.abs(est)) or 1) * 0.5
    f = min(3.0, dur / 3)
    for c in range(2):
        est[:, c] = _fade(est[:, c], f, f)
    return est.astype(np.float32)


EFEITOS = {   # id -> (função, argumentos, humor)
    "whoosh_suave": (whoosh, {"dur": 0.9, "seed": 11}, ["transicao"]),
    "whoosh_rapido": (whoosh, {"dur": 0.45, "seed": 12}, ["transicao"]),
    "impacto_grave": (impacto, {"dur": 1.2, "grave": True}, ["revelacao"]),
    "impacto_suave": (impacto, {"dur": 0.8, "grave": False, "seed": 6}, ["revelacao"]),
    "tick": (tick, {}, ["detalhe"]),
    "pop": (pop, {}, ["detalhe"]),
    "riser_curto": (riser, {"dur": 2.0}, ["tensao"]),
    "riser_longo": (riser, {"dur": 4.0, "seed": 7}, ["tensao"]),
    "swell": (swell, {}, ["tensao"]),
    "sino": (sino, {}, ["destaque"]),
}
CAMADAS = {   # id -> (tipo, humor)
    "camada_sombria": ("sombrio", ["misterio", "dramatico"]),
    "camada_clara": ("claro", ["calmo"]),
}


def salvar_wav(caminho: Path, x: np.ndarray) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    canais = 1 if pcm.ndim == 1 else pcm.shape[1]
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(canais)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
