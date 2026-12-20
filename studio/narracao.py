"""Passo 6: narração (Google TTS) bloco a bloco + tempo de cada palavra (Whisper) + calibração.

  python -m studio.narracao --marca pratikamente --slug SLUG [--aprovado]
Lê producao/<marca>/<slug>/roteiro.json. Grava out/narracao/<marca>/<slug>/{narracao.wav,narracao.mp3,tempos.json,relatorio.md}.
Código de saída: 0 ok; 2 roteiro exige decisão humana (use --aprovado); 1 erro.
"""
import argparse
import difflib
import io
import json
import re
import shutil
import subprocess
import sys
import unicodedata
import wave
from pathlib import Path

import numpy as np

from . import config, tts

PAUSA_S = 0.28          # pausa entre blocos
PAUSA_GANCHO_S = 0.45   # pausa depois do gancho
MARGEM_S = 0.06         # sobra deixada ao aparar silêncio
LIMIAR = 0.01           # amplitude (0-1) abaixo da qual é silêncio
SOBRA_S = 6.0           # abertura + encerramento (fórmula do roteiro)


def _norm(p: str) -> str:
    p = unicodedata.normalize("NFD", p.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in p if unicodedata.category(c) != "Mn"))


def ler_wav(dados: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(dados)) as w:
        sr, n = w.getframerate(), w.getnframes()
        x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    return x, sr


def aparar(x: np.ndarray, sr: int) -> np.ndarray:
    idx = np.where(np.abs(x) > LIMIAR)[0]
    if len(idx) == 0:
        return x
    m = int(MARGEM_S * sr)
    return x[max(0, idx[0] - m): min(len(x), idx[-1] + m)]


def escrever_wav(caminho: Path, x: np.ndarray, sr: int) -> None:
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def distribuir(palavras: list[str], t0: float, t1: float) -> list[dict]:
    """Reparte o tempo entre as palavras proporcionalmente ao tamanho (reserva e preenchimento de lacunas)."""
    pesos = [max(2, len(_norm(p))) for p in palavras]
    total, t, out = sum(pesos), t0, []
    for p, w in zip(palavras, pesos):
        d = (t1 - t0) * w / total
        out.append({"w": p, "t0": round(t, 3), "t1": round(t + d, 3)})
        t += d
    return out


def alinhar(palavras: list[str], ouvidas: list[tuple[str, float, float]], t0: float, t1: float) -> tuple[list[dict], float]:
    """Casa as palavras do roteiro com as reconhecidas pelo Whisper. Devolve (palavras com tempo, fração casada)."""
    a, b = [_norm(p) for p in palavras], [_norm(o[0]) for o in ouvidas]
    res: list[dict | None] = [None] * len(palavras)
    casadas = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                res[i1 + k] = {"w": palavras[i1 + k], "t0": round(ouvidas[j1 + k][1], 3), "t1": round(ouvidas[j1 + k][2], 3)}
                casadas += 1
    # preenche lacunas entre palavras casadas, repartindo o tempo disponível
    i = 0
    while i < len(res):
        if res[i] is not None:
            i += 1
            continue
        j = i
        while j < len(res) and res[j] is None:
            j += 1
        ini = res[i - 1]["t1"] if i > 0 else t0
        fim = res[j]["t0"] if j < len(res) else t1
        for k, d in enumerate(distribuir(palavras[i:j], ini, max(fim, ini + 0.05 * (j - i)))):
            res[i + k] = d
        i = j
    # garante monotonia
    ult = t0
    for d in res:
        d["t0"] = round(max(d["t0"], ult), 3)
        d["t1"] = round(max(d["t1"], d["t0"] + 0.03), 3)
        ult = d["t1"]
    return res, casadas / max(1, len(palavras))


_MODELO = None


def transcrever_whisper(wav: Path) -> list[tuple[str, float, float]]:
    global _MODELO
    if _MODELO is None:
        from faster_whisper import WhisperModel
        try:
            _MODELO = WhisperModel("small", device="cpu", compute_type="int8")
        except Exception:  # noqa: BLE001
            import traceback
            print("⚠️ Falha ao carregar o Whisper:\n" + "".join(traceback.format_exc().splitlines(True)[-8:]), flush=True)
            raise
    x, sr = ler_wav(wav.read_bytes())
    from scipy.signal import resample_poly
    from math import gcd
    g = gcd(16000, sr)
    audio = resample_poly(x, 16000 // g, sr // g).astype(np.float32)  # evita o decodificador de áudio (av) do faster-whisper
    segs, _ = _MODELO.transcribe(audio, language="pt", word_timestamps=True, vad_filter=False)
    return [(w.word.strip(), float(w.start or 0.0), float(w.end or 0.0)) for s in segs for w in (s.words or [])]


def sintetizar_blocos(blocos: list[dict], voz: str, velocidade: float, tok: str) -> list[tuple[np.ndarray, int]]:
    return [ler_wav(tts.synthesize(b["narracao"], voz, tok, rate=velocidade)) for b in blocos]


def montar(blocos: list[dict], audios: list[tuple[np.ndarray, int]], pasta: Path, transcrever=transcrever_whisper) -> dict:
    sr = audios[0][1]
    pedacos, linha, t, metodo, qual = [], [], 0.0, "whisper", []
    for i, (b, (x, _)) in enumerate(zip(blocos, audios)):
        x = aparar(x, sr)
        dur = len(x) / sr
        palavras = b["narracao"].split()
        try:
            tmp = pasta / f"_bloco{i}.wav"
            escrever_wav(tmp, x, sr)
            ouvidas = transcrever(tmp)
            tmp.unlink(missing_ok=True)
            pal, frac = alinhar(palavras, ouvidas, 0.0, dur)
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ Whisper indisponível no bloco {i + 1} ({type(e).__name__}: {str(e)[:120]}); usando tempo proporcional.", flush=True)
            pal, frac, metodo = distribuir(palavras, 0.0, dur), 0.0, "proporcional"
        qual.append(frac)
        pal = [{"w": p["w"], "t0": round(p["t0"] + t, 3), "t1": round(p["t1"] + t, 3)} for p in pal]
        pausa = PAUSA_GANCHO_S if b["funcao"] == "gancho" else PAUSA_S
        if i == len(blocos) - 1:
            pausa = 0.0
        linha.append({"i": i + 1, "funcao": b["funcao"], "fala_inicio": round(t, 3), "fala_fim": round(t + dur, 3),
                      "inicio": round(t, 3), "fim": round(t + dur + pausa, 3), "texto": b["narracao"], "palavras": pal})
        pedacos += [x, np.zeros(int(pausa * sr), dtype=np.float32)]
        t += dur + pausa
    escrever_wav(pasta / "narracao.wav", np.concatenate(pedacos), sr)
    fala = sum(b["fala_fim"] - b["fala_inicio"] for b in linha)
    n_pal = sum(len(b["palavras"]) for b in linha)
    return {"duracao": round(t, 3), "fala_s": round(fala, 3), "palavras": n_pal, "palavras_por_s_medido": round(n_pal / fala, 3),
            "metodo_tempos": metodo, "qualidade_alinhamento": round(sum(qual) / len(qual), 3), "sample_rate": sr, "blocos": linha}


def calibrar(info: dict, brand: config.Brand, studio: config.Studio) -> dict:
    lim = studio.limites
    total = info["duracao"] + SOBRA_S
    medido = info["palavras_por_s_medido"]
    alvo = lim.vertical_alvo_s
    ok = lim.vertical_min_s <= total <= lim.vertical_max_s
    # velocidade que levaria o total ao alvo (a fala escala com 1/velocidade; pausas e sobra ficam fixas)
    fala_alvo = max(1.0, alvo - SOBRA_S - (info["duracao"] - info["fala_s"]))
    sugestao = round(min(1.15, max(0.85, brand.voz.velocidade * info["fala_s"] / fala_alvo)), 2)
    return {"total_com_abertura_s": round(total, 1), "dentro_da_janela": ok, "janela": [lim.vertical_min_s, lim.vertical_max_s],
            "palavras_por_s_medido": medido, "velocidade_atual": brand.voz.velocidade, "velocidade_sugerida": sugestao,
            "palavras_por_s_sugerido": round(medido * sugestao / brand.voz.velocidade, 2)}


def mp3(wav: Path, destino: Path) -> None:
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ac", "1", "-b:a", "160k", str(destino)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("ffmpeg falhou: " + r.stderr[-200:])


def executar(marca: str, slug: str, aprovado: bool = False, root: Path = config.ROOT, saida: Path | None = None, transcrever=transcrever_whisper) -> int:
    studio, brands = config.load_studio(root), config.load_brands(root)
    if marca not in brands:
        print(f"❌ marca desconhecida: {marca}")
        return 1
    brand = brands[marca]
    arq = root / "producao" / marca / slug / "roteiro.json"
    if not arq.exists():
        print(f"❌ {arq} não existe. Rode antes *Gerar roteiro* (ele salva em producao/).")
        return 1
    dados = json.loads(arq.read_text(encoding="utf-8"))
    if dados.get("exige_humano") and not aprovado:
        print("⏸️ O roteiro exige decisão humana. Leia producao/.../roteiro.md e rode de novo com 'aprovado' marcado.")
        return 2
    if not brand.voz.nome:
        print("❌ voz não definida na marca")
        return 1
    blocos = [{"funcao": b["funcao"], "narracao": b["narracao"]} for b in dados["roteiro"]["blocos"]]
    pasta = (saida or root / "out" / "narracao") / marca / slug
    pasta.mkdir(parents=True, exist_ok=True)
    print(f"Sintetizando {len(blocos)} blocos com {brand.voz.nome} (velocidade {brand.voz.velocidade})…", flush=True)
    audios = sintetizar_blocos(blocos, brand.voz.nome, brand.voz.velocidade, tts.token())
    info = montar(blocos, audios, pasta, transcrever)
    cal = calibrar(info, brand, studio)
    info.update({"voz": brand.voz.nome, "velocidade": brand.voz.velocidade, "calibracao": cal, "marca": marca, "slug": slug})
    (pasta / "tempos.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    if shutil.which("ffmpeg"):
        mp3(pasta / "narracao.wav", pasta / "narracao.mp3")
    rel = [f"# Narração: {dados['artigo']['titulo']}", "",
           f"Duração da fala + pausas: **{info['duracao']:.1f} s** · com abertura/encerramento: **{cal['total_com_abertura_s']} s** "
           f"(janela {cal['janela'][0]:.0f}–{cal['janela'][1]:.0f} s: {'✅ dentro' if cal['dentro_da_janela'] else '❌ fora'})",
           f"Palavras por segundo medidas: **{cal['palavras_por_s_medido']}** (config atual: {brand.voz.palavras_por_s})",
           f"Velocidade da voz: {cal['velocidade_atual']} (sugerida para chegar perto de {studio.limites.vertical_alvo_s:.0f} s: {cal['velocidade_sugerida']}; então `palavras_por_s` ≈ {cal['palavras_por_s_sugerido']})",
           f"Tempos por palavra: {info['metodo_tempos']} · alinhamento {info['qualidade_alinhamento']:.0%}", ""]
    (pasta / "relatorio.md").write_text("\n".join(rel), encoding="utf-8")
    print("\n".join(rel))
    if not cal["dentro_da_janela"]:
        print("⚠️ Duração fora da janela: ajuste `voz.velocidade` na marca (veja a sugestão) e rode de novo.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--marca", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--aprovado", action="store_true")
    a = ap.parse_args(argv)
    return executar(a.marca, a.slug, a.aprovado)


if __name__ == "__main__":
    sys.exit(main())
