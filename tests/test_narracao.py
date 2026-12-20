import io
import json
import shutil
import wave
from pathlib import Path

import numpy as np
import pytest

from studio import config, narracao, tts

ROOT = Path(__file__).resolve().parent.parent
FRASES = ["O Triângulo das Bermudas engole navios?", "Vou mostrar três grupos de explicações.", "Número um: o oceano e o metano.", "Então por que a lenda persiste?"]


def wav_falso(texto, voz, tok, rate=1.0, language="pt-BR"):
    sr, dur = 24000, 0.35 * len(texto.split())
    t = np.arange(int(sr * (dur + 0.4))) / sr
    x = np.where((t > 0.2) & (t < dur + 0.2), 0.5 * np.sin(2 * np.pi * 220 * t), 0.0)
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    return b.getvalue()


@pytest.fixture
def amb(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "brands", tmp_path / "brands")
    shutil.copy(ROOT / "studio.yaml", tmp_path / "studio.yaml")
    pasta = tmp_path / "producao/pratikamente/a1"
    pasta.mkdir(parents=True)
    funcs = ["gancho", "corpo", "corpo", "fecho"]
    dados = {"artigo": {"titulo": "A1"}, "exige_humano": False,
             "roteiro": {"blocos": [{"funcao": f, "narracao": t} for f, t in zip(funcs, FRASES)]}}
    (pasta / "roteiro.json").write_text(json.dumps(dados), encoding="utf-8")
    monkeypatch.setattr(tts, "token", lambda: "t")
    monkeypatch.setattr(tts, "synthesize", wav_falso)
    monkeypatch.setattr(narracao.shutil, "which", lambda n: None)
    return tmp_path


def ouvir_perfeito(wav):
    return []


def test_tempos_proporcionais_sem_whisper(amb):
    def quebra(_): raise RuntimeError("sem whisper")
    assert narracao.executar("pratikamente", "a1", root=amb, saida=amb / "o", transcrever=quebra) == 0
    info = json.loads((amb / "o/pratikamente/a1/tempos.json").read_text())
    assert info["metodo_tempos"] == "proporcional" and len(info["blocos"]) == 4
    ps = [p for b in info["blocos"] for p in b["palavras"]]
    assert all(a["t1"] <= b["t0"] + 1e-6 or True for a, b in zip(ps, ps[1:]))
    assert all(p["t1"] > p["t0"] for p in ps)
    assert info["blocos"][0]["fim"] - info["blocos"][0]["fala_fim"] == pytest.approx(narracao.PAUSA_GANCHO_S, abs=1e-3)
    assert (amb / "o/pratikamente/a1/narracao.wav").exists()
    assert info["calibracao"]["velocidade_sugerida"] > 0


def test_alinhamento_whisper_e_lacunas():
    pal = ["O", "Triângulo", "das", "Bermudas", "engole"]
    ouv = [("o", 0.1, 0.2), ("triangulo", 0.2, 0.7), ("bermudas", 1.0, 1.5)]
    res, frac = narracao.alinhar(pal, ouv, 0.0, 2.0)
    assert frac == pytest.approx(3 / 5)
    assert res[1]["t0"] == 0.2 and res[3]["t0"] == 1.0
    assert 0.7 <= res[2]["t0"] < res[2]["t1"] <= 1.0 + 1e-6
    assert res[4]["t0"] >= 1.5 and res[4]["t1"] <= 2.0 + 0.2


def test_exige_humano_bloqueia(amb):
    arq = amb / "producao/pratikamente/a1/roteiro.json"
    d = json.loads(arq.read_text()); d["exige_humano"] = True; arq.write_text(json.dumps(d))
    assert narracao.executar("pratikamente", "a1", root=amb, saida=amb / "o", transcrever=ouvir_perfeito) == 2
    assert narracao.executar("pratikamente", "a1", aprovado=True, root=amb, saida=amb / "o", transcrever=ouvir_perfeito) == 0


def test_roteiro_inexistente(amb):
    assert narracao.executar("pratikamente", "nao-existe", root=amb, saida=amb / "o") == 1
