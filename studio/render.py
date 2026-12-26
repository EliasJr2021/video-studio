"""Passo 8: monta o vídeo vertical (MP4 1080x1920, 30 fps) a partir de cenas.json + narração.

  python -m studio.render --marca pratikamente --slug SLUG [--quadros]
Lê out/cenas/<marca>/<slug>/{cenas.json,img_XX.jpg} e out/narracao/<marca>/<slug>/narracao.wav.
Grava out/video/<marca>/<slug>/{video.mp4,thumb.jpg,quadros/,relatorio.md}.
Imagens com zoom/pan e transições suaves, texto de tela, legendas palavra a palavra, rótulo de IA fixo, cartão final,
narração + música (com atenuação sob a voz) + efeitos, normalizado em -14 LUFS.
"""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import biblioteca, config

W, H, FPS = 1080, 1920, 30
FONTES = config.ROOT / "assets" / "fonts"
XF = 0.30                    # duração da transição entre cenas
ZOOM = 0.10                  # amplitude do zoom
LEGENDA_Y = 1250             # centro vertical das legendas (acima da área coberta pelos botões das redes)
TELA_Y = 240                 # topo do texto de tela


def hex_rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def fonte(arquivo: str, tam: int, root: Path = config.ROOT) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(root / "assets" / "fonts" / arquivo), tam)


def quebrar(draw: ImageDraw.ImageDraw, texto: str, f, largura: int) -> list[str]:
    linhas, atual = [], ""
    for p in texto.split():
        t = f"{atual} {p}".strip()
        if draw.textlength(t, font=f) <= largura or not atual:
            atual = t
        else:
            linhas.append(atual)
            atual = p
    return linhas + ([atual] if atual else [])


# ───────── camadas de texto (RGBA, pré-renderizadas) ─────────
def camada_rotulo(texto: str, root: Path) -> tuple[np.ndarray, int, int]:
    f = fonte("Lato-Bold.ttf", 30, root)
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    w = int(d.textlength(texto, font=f)) + 44
    im = Image.new("RGBA", (w, 58), (0, 0, 0, 0))
    g = ImageDraw.Draw(im)
    g.rounded_rectangle((0, 0, w - 1, 57), radius=29, fill=(0, 0, 0, 150))
    g.text((22, 11), texto, font=f, fill=(255, 255, 255, 235))
    return np.array(im), 40, 64


def camada_tela(texto: str, cor_texto, cor_dest, root: Path) -> tuple[np.ndarray, int, int]:
    f = fonte("Anton-Regular.ttf", 82, root)
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    linhas = quebrar(d, texto.upper(), f, 860)[:3]
    alt = len(linhas) * 100 + 44
    larg = int(max(d.textlength(l, font=f) for l in linhas)) + 90
    im = Image.new("RGBA", (larg, alt), (0, 0, 0, 0))
    g = ImageDraw.Draw(im)
    g.rounded_rectangle((0, 0, larg - 1, alt - 1), radius=22, fill=(8, 10, 24, 175))
    g.rounded_rectangle((0, 0, 14, alt - 1), radius=7, fill=(*cor_dest, 255))
    for i, l in enumerate(linhas):
        g.text((48, 20 + i * 100), l, font=f, fill=(*cor_texto, 255))
    return np.array(im), (W - larg) // 2, TELA_Y


def grupos_legenda(palavras: list[dict]) -> list[list[int]]:
    """Agrupa palavras em trechos curtos (até 3 palavras / 26 caracteres, quebrando em pontuação)."""
    grupos, atual = [], []
    for i, p in enumerate(palavras):
        atual.append(i)
        n = sum(len(palavras[j]["w"]) for j in atual) + len(atual)
        if re.search(r"[.,;:!?…]$", p["w"]) or len(atual) >= 3 or n >= 26:
            grupos.append(atual)
            atual = []
    return grupos + ([atual] if atual else [])


def camada_legenda(palavras: list[str], ativa: int, cor_texto, cor_dest, root: Path) -> tuple[np.ndarray, int, int]:
    f = fonte("Lato-Black.ttf", 78, root)
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    esp = d.textlength(" ", font=f)
    larguras = [d.textlength(p, font=f) for p in palavras]
    total = sum(larguras) + esp * (len(palavras) - 1)
    linhas = [palavras]
    if total > W - 120 and len(palavras) > 1:       # quebra em duas linhas
        m = math.ceil(len(palavras) / 2)
        linhas = [palavras[:m], palavras[m:]]
    alt = len(linhas) * 104 + 30
    im = Image.new("RGBA", (W, alt), (0, 0, 0, 0))
    g = ImageDraw.Draw(im)
    k = 0
    for li, ln in enumerate(linhas):
        ws = [d.textlength(p, font=f) for p in ln]
        x = (W - (sum(ws) + esp * (len(ln) - 1))) / 2
        for p, wd in zip(ln, ws):
            cor = (*cor_dest, 255) if k == ativa else (*cor_texto, 255)
            g.text((x, 14 + li * 104), p, font=f, fill=cor, stroke_width=8, stroke_fill=(0, 0, 0, 255))
            x += wd + esp
            k += 1
    return np.array(im), 0, LEGENDA_Y - alt // 2


def compor(frame: np.ndarray, camada: tuple[np.ndarray, int, int], fade: float = 1.0) -> None:
    """Mistura uma camada RGBA (com recorte nas bordas) sobre o quadro BGR, in place."""
    arr, x, y = camada
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0 or fade <= 0:
        return
    sub = arr[y0 - y:y1 - y, x0 - x:x1 - x]
    a = (sub[..., 3:4].astype(np.float32) / 255.0) * fade
    rgb = sub[..., 2::-1].astype(np.float32)           # RGB → BGR
    reg = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = (reg * (1 - a) + rgb * a).astype(np.uint8)


# ───────── fundo: imagens, movimento e cartão final ─────────
def sombrear(img: np.ndarray) -> np.ndarray:
    """Escurece topo e base para dar leitura ao texto."""
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    sombra = np.clip(0.38 * (1 - y / 0.18), 0, 0.38) + np.clip(0.60 * (y - 0.50) / 0.50, 0, 0.60)
    return (img.astype(np.float32) * (1 - sombra)).astype(np.uint8)


def carregar(caminho: Path) -> np.ndarray:
    im = cv2.imread(str(caminho))
    if im is None:
        raise RuntimeError(f"imagem ilegível: {caminho}")
    return sombrear(cv2.resize(im, (W, H), interpolation=cv2.INTER_AREA if im.shape[1] > W else cv2.INTER_CUBIC))


def suave(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return p * p * (3 - 2 * p)


def movimento(img: np.ndarray, tipo: str, p: float) -> np.ndarray:
    p = suave(p)
    if tipo == "zoom_in":
        s, off = 1 + ZOOM * p, 0.0
    elif tipo == "zoom_out":
        s, off = 1 + ZOOM * (1 - p), 0.0
    else:
        s = 1 + ZOOM
        mx = (s - 1) * W / 2
        off = mx * (1 - 2 * p) if tipo == "pan_esquerda" else mx * (2 * p - 1)
    M = np.float32([[s, 0, (1 - s) * W / 2 + off], [0, s, (1 - s) * H / 2]])
    return cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def cartao_final(plano: dict, root: Path) -> np.ndarray:
    cores = plano["cores"]
    fundo, prim, txt = hex_rgb(cores["cor_fundo"]), hex_rgb(cores["cor_primaria"]), hex_rgb(cores["cor_texto"])
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    base = np.array(fundo, np.float32)[None, None, :] * (1 - 0.35 * y) + np.array(prim, np.float32)[None, None, :] * (0.10 * y)
    im = Image.fromarray(np.broadcast_to(base, (H, W, 3)).astype(np.uint8))
    g = ImageDraw.Draw(im)
    enc = plano["encerramento"]
    fn = fonte("Anton-Regular.ttf", 190, root)
    nome = enc["texto_marca"].upper()
    while g.textlength(nome, font=fn) > W - 140 and fn.size > 80:
        fn = fonte("Anton-Regular.ttf", fn.size - 10, root)
    g.text((W / 2, 820), nome, font=fn, fill=prim, anchor="mm")
    g.rectangle((W / 2 - 110, 930, W / 2 + 110, 938), fill=txt)
    g.text((W / 2, 1020), enc["site"].replace("https://", "").replace("http://", "").rstrip("/"),
           font=fonte("Lato-Bold.ttf", 54, root), fill=txt, anchor="mm")
    g.text((W / 2, 1480), enc["rotulo_ia"], font=fonte("Lato-Regular.ttf", 38, root), fill=(*txt,), anchor="mm")
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)


# ───────── composição dos quadros ─────────
class Montador:
    def __init__(self, plano: dict, pasta_img: Path, root: Path = config.ROOT):
        self.plano, self.root = plano, root
        self.cenas = plano["cenas"]
        self.imgs = [carregar(pasta_img / c["imagem"]) for c in self.cenas]
        self.cartao = cartao_final(plano, root)
        cores = plano["cores"]
        self.cor_t, self.cor_d = hex_rgb(cores["cor_texto"]), hex_rgb(cores["cor_primaria"])
        self.rotulo = camada_rotulo(plano["rotulo_ia"]["texto"], root)
        self.telas = [camada_tela(c["texto_tela"], self.cor_t, self.cor_d, root) if c["texto_tela"] else None for c in self.cenas]
        self.fim_audio = plano["encerramento"]["inicio"]
        palavras = [p for c in self.cenas for p in c["palavras"]]
        self.palavras = palavras
        self.grupos = grupos_legenda(palavras)
        self._cache: dict[tuple[int, int], tuple] = {}
        self.limites = [c["fim"] for c in self.cenas]

    def _cena(self, i: int, t: float) -> np.ndarray:
        c = self.cenas[i]
        p = (t - c["inicio"]) / max(0.001, c["fim"] - c["inicio"])
        return movimento(self.imgs[i], c["movimento"], p)

    def fundo(self, t: float) -> np.ndarray:
        n = len(self.cenas)
        for k in range(n):                              # k = fronteira entre a cena k e a seguinte (ou o cartão final)
            b = self.cenas[k]["fim"]
            if abs(t - b) < XF / 2:
                w = (t - (b - XF / 2)) / XF
                a = self._cena(k, t)
                bimg = self._cena(k + 1, t) if k + 1 < n else self.cartao
                return cv2.addWeighted(a, 1 - w, bimg, w, 0)
        if t >= self.fim_audio + XF / 2 - 1e-6:
            return self.cartao.copy()
        i = next((k for k in range(n) if t < self.cenas[k]["fim"]), n - 1)
        return self._cena(i, t)

    def legenda_em(self, t: float):
        """(índice do grupo, índice da palavra ativa dentro do grupo) ou None."""
        for gi, g in enumerate(self.grupos):
            ini = self.palavras[g[0]]["t0"] - 0.04
            prox = self.palavras[self.grupos[gi + 1][0]]["t0"] - 0.04 if gi + 1 < len(self.grupos) else 1e9
            fim = min(self.palavras[g[-1]]["t1"] + 0.30, prox)
            if ini <= t < fim:
                ativa = 0
                for k, j in enumerate(g):
                    if self.palavras[j]["t0"] <= t:
                        ativa = k
                return gi, ativa
        return None

    def quadro(self, t: float) -> np.ndarray:
        f = self.fundo(t)
        em_cartao = t >= self.fim_audio + XF / 2 - 1e-6
        if not em_cartao:
            # texto de tela
            for i, c in enumerate(self.cenas):
                if self.telas[i] is None or not (c["inicio"] <= t < c["fim"]):
                    continue
                base = c["inicio"] if i > 0 else 0.5
                ini = base + c["texto_tela_em"]
                fade = min(1.0, (t - ini) / 0.25, (c["fim"] - t) / 0.2 + 0.0)
                compor(f, self.telas[i], max(0.0, fade))
                break
            leg = self.legenda_em(t)
            if leg:
                gi, ativa = leg
                chave = (gi, ativa)
                if chave not in self._cache:
                    g = self.grupos[gi]
                    self._cache[chave] = camada_legenda([self.palavras[j]["w"] for j in g], ativa, self.cor_t, self.cor_d, self.root)
                compor(f, self._cache[chave])
        compor(f, self.rotulo)
        return f


# ───────── áudio ─────────
def humor_da(plano: dict, roteiro_serie: str = "") -> str:
    s = (roteiro_serie + " " + plano.get("titulo", "")).lower()
    if any(k in s for k in ("mist", "enigma", "mito", "lenda")):
        return "misterio"
    if any(k in s for k in ("guerra", "batalha", "revolu", "imperio", "império")):
        return "dramatico"
    return "calmo"


def montar_audio(plano: dict, narracao: Path, destino: Path, root: Path) -> dict:
    total = plano["duracao_total_s"]
    humor = humor_da(plano)
    musica = biblioteca.escolher_musica(humor, f"{plano['marca']}:{plano['slug']}", min_s=total, root=root)
    whoosh = biblioteca.efeito("whoosh_rapido", root)
    pop = biblioteca.efeito("pop", root)
    entradas = ["-i", str(narracao)]
    filtros = [f"[0:a]adelay={int(plano['abertura_s'] * 1000)}|{int(plano['abertura_s'] * 1000)},apad=whole_dur={total},aformat=sample_rates=44100:channel_layouts=stereo[nar0]"]
    mix = ["[nar]"]
    n = 1
    tem_musica = bool(musica and (root / musica["arquivo"]).exists())
    filtros.append("[nar0]asplit=2[nar][nar2]" if tem_musica else "[nar0]anull[nar]")
    if tem_musica:
        entradas += ["-stream_loop", "-1", "-i", str(root / musica["arquivo"])]
        filtros.append(f"[{n}:a]atrim=0:{total},asetpts=N/SR/TB,aformat=sample_rates=44100:channel_layouts=stereo,volume=0.16,"
                       f"afade=t=in:d=1.5,afade=t=out:st={total - 2.5}:d=2.5[mus0]")
        filtros.append("[mus0][nar2]sidechaincompress=threshold=0.02:ratio=6:attack=30:release=500[mus]")
        mix.append("[mus]")
        n += 1
    else:
        print("⚠️ sem música na biblioteca; vídeo só com narração e efeitos.", flush=True)
    for efe, instantes, vol in ((whoosh, [c["fim"] for c in plano["cenas"][:-1]], 0.22),
                                (pop, [c["inicio"] + c["texto_tela_em"] + (0.5 if i == 0 else 0.0) for i, c in enumerate(plano["cenas"]) if c["texto_tela"]], 0.15)):
        if not efe or not (root / efe["arquivo"]).exists() or not instantes:
            continue
        entradas += ["-i", str(root / efe["arquivo"])]
        k = len(instantes)
        filtros.append(f"[{n}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={vol},asplit={k}" + "".join(f"[s{n}_{j}]" for j in range(k)))
        for j, ts in enumerate(instantes):
            ms = max(0, int((ts - 0.12) * 1000))
            filtros.append(f"[s{n}_{j}]adelay={ms}|{ms}[d{n}_{j}]")
            mix.append(f"[d{n}_{j}]")
        n += 1
    filtros.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.95,loudnorm=I=-14:TP=-1.5:LRA=11,atrim=0:{total},aformat=sample_rates=44100:channel_layouts=stereo[out]")
    cmd = ["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex", ";".join(filtros), "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(destino)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("ffmpeg (áudio) falhou: " + r.stderr[-600:])
    return {"musica": musica["id"] if musica else None, "humor": humor, "credito": biblioteca.creditos([musica]) if musica else ""}


# ───────── vídeo ─────────
def renderizar(montador: Montador, total: float, destino_video: Path) -> None:
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS), "-an", str(destino_video)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    n = int(round(total * FPS))
    try:
        for k in range(n):
            p.stdin.write(montador.quadro(k / FPS).tobytes())
            if k % 300 == 0:
                print(f"  quadro {k}/{n}", flush=True)
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read().decode(errors="ignore")
    if p.wait():
        raise RuntimeError("ffmpeg (vídeo) falhou: " + err[-600:])


def juntar(video: Path, audio: Path, destino: Path) -> None:
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(audio), "-c:v", "copy", "-c:a", "copy",
                        "-movflags", "+faststart", "-shortest", str(destino)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("ffmpeg (junção) falhou: " + r.stderr[-400:])


def duracao(caminho: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(caminho)], capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def executar(marca: str, slug: str, quadros: bool = False, root: Path = config.ROOT, base: Path | None = None) -> int:
    base = base or root / "out"
    pc, pn, pv = base / "cenas" / marca / slug, base / "narracao" / marca / slug, base / "video" / marca / slug
    if not (pc / "cenas.json").exists() or not (pn / "narracao.wav").exists():
        print(f"❌ faltam cenas.json em {pc} ou narracao.wav em {pn}. Rode antes narração e cenas.")
        return 1
    for b in ("ffmpeg", "ffprobe"):
        if not shutil.which(b):
            print(f"❌ {b} não encontrado.")
            return 1
    plano = json.loads((pc / "cenas.json").read_text(encoding="utf-8"))
    if any(c.get("imagem_placeholder") for c in plano["cenas"]):
        print("⚠️ há cenas com cartão neutro; o vídeo sai, mas revise as imagens.", flush=True)
    pv.mkdir(parents=True, exist_ok=True)
    m = Montador(plano, pc, root)
    total = plano["duracao_total_s"]
    if quadros:
        (pv / "quadros").mkdir(exist_ok=True)
        cs = plano["cenas"]
        pontos = {1.5, 3.0, total - 2.0, cs[-1]["inicio"] + 1.5, cs[len(cs) // 2]["inicio"] + 2.5}
        for k in (2, 3):
            if k < len(cs):
                pontos.add(cs[k]["inicio"] + (2.0 if k == 2 else -0.05))
        for t in sorted(p for p in pontos if 0 <= p < total):
            cv2.imwrite(str(pv / "quadros" / f"q_{t:05.1f}.jpg"), m.quadro(t), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print("Montando áudio…", flush=True)
    info = montar_audio(plano, pn / "narracao.wav", pv / "audio.m4a", root)
    print("Renderizando quadros…", flush=True)
    renderizar(m, total, pv / "mudo.mp4")
    juntar(pv / "mudo.mp4", pv / "audio.m4a", pv / "video.mp4")
    (pv / "mudo.mp4").unlink(missing_ok=True)
    cv2.imwrite(str(pv / "thumb.jpg"), m.quadro(2.2), [cv2.IMWRITE_JPEG_QUALITY, 90])
    d = duracao(pv / "video.mp4")
    rel = [f"# Vídeo: {plano['titulo']}", "", f"Duração: **{d:.1f} s** (planejado {total:.1f} s) · {W}x{H} · {FPS} fps · {(pv / 'video.mp4').stat().st_size / 1e6:.1f} MB",
           f"Música: {info['musica'] or 'nenhuma'} (clima {info['humor']})", f"Rótulo de IA: sempre visível · cartão final com marca e site"]
    if info["credito"]:
        rel.append(f"Crédito para a descrição: {info['credito']}")
    (pv / "audio_info.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    (pv / "relatorio.md").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--marca", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--quadros", action="store_true", help="também grava quadros de amostra")
    a = ap.parse_args(argv)
    return executar(a.marca, a.slug, a.quadros)


if __name__ == "__main__":
    sys.exit(main())
