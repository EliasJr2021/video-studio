import json
import shutil
import wave
from pathlib import Path

import cv2
import numpy as np
import pytest

from studio import config, render

ROOT = Path(__file__).resolve().parent.parent
tem_ffmpeg = shutil.which("ffmpeg") and shutil.which("ffprobe")


def palavras(t0, textos, passo=0.4):
    return [{"w": w, "t0": round(t0 + i * passo, 3), "t1": round(t0 + (i + 1) * passo, 3)} for i, w in enumerate(textos)]


def plano_falso(n=3, dur=4.0):
    cenas = []
    for i in range(n):
        ini = 0.0 if i == 0 else i * dur
        cenas.append({"i": i + 1, "funcao": "corpo", "inicio": ini, "fim": (i + 1) * dur, "imagem": f"img_{i+1:02d}.jpg",
                      "movimento": ["zoom_in", "pan_esquerda", "zoom_out", "pan_direita"][i % 4], "tipo_visual": "imagem",
                      "texto_tela": f"Cena {i+1}", "texto_tela_em": 0.5, "narracao": "x",
                      "palavras": palavras(i * dur + 0.5, ["uma", "frase", "curta,", "para", "testar"])})
    total = n * dur
    return {"marca": "pratikamente", "slug": "t", "titulo": "Teste", "abertura_s": 0.5, "audio_duracao_s": total - 0.5,
            "cores": {"cor_primaria": "#2EC4B6", "cor_fundo": "#0E1020", "cor_texto": "#F4F2FA"},
            "rotulo_ia": {"texto": "Imagens geradas por IA", "sempre_visivel": True},
            "encerramento": {"inicio": total, "fim": total + 3.0, "texto_marca": "Pratikamente", "site": "https://pratikamente.com.br",
                             "rotulo_ia": "Imagens geradas por IA"},
            "duracao_total_s": total + 3.0, "cenas": cenas}


def prepara(tmp, n=3):
    plano = plano_falso(n)
    pc = tmp / "out/cenas/pratikamente/t"
    pc.mkdir(parents=True)
    for c in plano["cenas"]:
        img = np.full((1920, 1080, 3), (90, 50, 30), np.uint8)
        cv2.circle(img, (540, 900), 300, (200, 220, 40), 12)
        cv2.imwrite(str(pc / c["imagem"]), img)
    (pc / "cenas.json").write_text(json.dumps(plano))
    pn = tmp / "out/narracao/pratikamente/t"
    pn.mkdir(parents=True)
    sr = 24000
    t = np.arange(int(sr * plano["audio_duracao_s"])) / sr
    with wave.open(str(pn / "narracao.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((0.2 * np.sin(2 * np.pi * 200 * t) * 32767).astype(np.int16).tobytes())
    shutil.copytree(ROOT / "assets/fonts", tmp / "assets/fonts")
    return plano


def test_grupos_e_quebra():
    ps = palavras(0, ["um", "dois", "três.", "quatro", "cinco"])
    assert render.grupos_legenda(ps) == [[0, 1, 2], [3, 4]]


def test_movimento_preserva_formato():
    img = np.zeros((1920, 1080, 3), np.uint8)
    for tipo in ("zoom_in", "zoom_out", "pan_esquerda", "pan_direita"):
        for p in (0, 0.5, 1):
            assert render.movimento(img, tipo, p).shape == (1920, 1080, 3)


def test_compor_recorta_bordas():
    f = np.zeros((1920, 1080, 3), np.uint8)
    cam = (np.full((100, 100, 4), 255, np.uint8), 1050, 1900)     # sai da tela
    render.compor(f, cam)
    assert f[1900:, 1050:].min() == 255 and f.sum() > 0
    render.compor(f, (cam[0], 5000, 5000))                         # totalmente fora: sem erro


def test_quadros_sem_ffmpeg(tmp_path):
    plano = prepara(tmp_path)
    m = render.Montador(plano, tmp_path / "out/cenas/pratikamente/t", tmp_path)
    for t in (0.0, 1.0, 3.9, 4.0, 6.0, 11.9, 12.1, 13.0):
        assert m.quadro(t).shape == (1920, 1080, 3)
    cartao = m.quadro(13.0)
    assert not np.array_equal(cartao, m.quadro(1.0))


@pytest.mark.skipif(not tem_ffmpeg, reason="ffmpeg ausente")
def test_render_completo(tmp_path):
    prepara(tmp_path, n=2)
    assert render.executar("pratikamente", "t", quadros=True, root=tmp_path, base=tmp_path / "out") == 0
    v = tmp_path / "out/video/pratikamente/t/video.mp4"
    assert v.exists() and abs(render.duracao(v) - 11.0) < 0.3
    assert (tmp_path / "out/video/pratikamente/t/thumb.jpg").exists()


def test_falta_insumos(tmp_path):
    assert render.executar("pratikamente", "nada", root=tmp_path, base=tmp_path / "out") == 1
