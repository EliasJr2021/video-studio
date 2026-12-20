"""Biblioteca de ativos sonoros: baixa músicas livres do Wikimedia Commons (licença conferida pela API),
gera efeitos e camadas por síntese, e registra tudo em assets/library.json e assets/LICENSES.md.

Pelo GitHub: Actions > Baixar ativos > Run workflow (o robô grava os arquivos no repositório).
Local:       python -m studio.ativos
"""
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests
import yaml

from . import config, sintese

ROOT = config.ROOT
API = "https://commons.wikimedia.org/w/api.php"
UA = "VideoStudioBot/1.0 (https://github.com/EliasJr2021/video-studio; automacao de videos educativos)"
MAX_BYTES = 90 * 1024 * 1024
MAX_SEG = 480                       # corta cada faixa em 8 min (tamanho do repositório)
LIC_SINTESE = "Original (gerado por código, sem IA)"
MARCA_INI, MARCA_FIM = "<!-- ATIVOS-INICIO -->", "<!-- ATIVOS-FIM -->"


# ───────────────────────── licença e Commons ─────────────────────────

def licenca_permitida(curta: str, copyrighted: str | None = None) -> bool:
    """Só CC0 ou domínio público. CC BY, CC BY-SA, GFDL etc. são recusadas."""
    s = (curta or "").strip().lower()
    if not s:
        return False
    if any(x in s for x in ("cc by", "cc-by", "by-sa", "gfdl", "gpl", "non-commercial", "noncommercial", "fair use")):
        return False
    return s.startswith("cc0") or "public domain" in s or s.startswith("pd") or "domínio público" in s or s == "cc zero"


def _limpa(v: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", v or "")).strip()


def commons_info(sessao, titulo: str) -> dict | None:
    r = sessao.get(API, params={
        "action": "query", "format": "json", "redirects": 1, "titles": "File:" + titulo, "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiextmetadatafilter": "LicenseShortName|Copyrighted|Artist|Credit|UsageTerms"}, timeout=40)
    r.raise_for_status()
    for pagina in (r.json().get("query", {}).get("pages", {}) or {}).values():
        if "missing" in pagina or not pagina.get("imageinfo"):
            return None
        ii = pagina["imageinfo"][0]
        meta = ii.get("extmetadata", {})
        val = lambda k: _limpa((meta.get(k) or {}).get("value", ""))  # noqa: E731
        return {"titulo": pagina.get("title", "").removeprefix("File:"), "url": ii.get("url", ""),
                "mime": ii.get("mime", ""), "bytes": ii.get("size", 0), "licenca": val("LicenseShortName"),
                "copyrighted": val("Copyrighted"), "autor": val("Artist") or val("Credit")}
    return None


def buscar_titulo(sessao, termo: str) -> str | None:
    r = sessao.get(API, params={"action": "query", "format": "json", "list": "search", "srnamespace": 6,
                                "srlimit": 3, "srsearch": termo}, timeout=40)
    r.raise_for_status()
    achados = r.json().get("query", {}).get("search", [])
    return achados[0]["title"].removeprefix("File:") if achados else None


# ───────────────────────── arquivos ─────────────────────────

def ffprobe_duracao(caminho: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1",
                          str(caminho)], capture_output=True, text=True)
    return float(out.stdout.strip() or 0)


def converter_mp3(origem: Path, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(origem), "-t", str(MAX_SEG), "-vn", "-ac", "2",
                          "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "96k", str(destino)],
                         capture_output=True, text=True)
    if res.returncode != 0 or not destino.exists():
        raise RuntimeError("ffmpeg falhou: " + res.stderr[-200:])


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def baixar(sessao, url: str, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    with sessao.get(url, stream=True, timeout=180) as r:
        r.raise_for_status()
        total = 0
        with open(destino, "wb") as f:
            for bloco in r.iter_content(1 << 20):
                total += len(bloco)
                if total > MAX_BYTES:
                    raise RuntimeError("arquivo maior que o limite")
                f.write(bloco)


# ───────────────────────── biblioteca ─────────────────────────

def carregar_biblioteca(root: Path = ROOT) -> dict:
    p = root / "assets" / "library.json"
    if p.exists():
        return {e["id"]: e for e in json.loads(p.read_text(encoding="utf-8")).get("itens", [])}
    return {}


def salvar_biblioteca(itens: dict, root: Path = ROOT) -> None:
    p = root / "assets" / "library.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    ordenados = sorted(itens.values(), key=lambda e: (e["tipo"], e["id"]))
    p.write_text(json.dumps({"versao": 1, "itens": ordenados}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def atualizar_licencas(itens: dict, root: Path = ROOT) -> None:
    p = root / "assets" / "LICENSES.md"
    texto = p.read_text(encoding="utf-8") if p.exists() else "# Registro de licenças dos ativos\n"
    linhas = ["| Ativo | Tipo | Origem | Licença |", "|---|---|---|---|"]
    for e in sorted(itens.values(), key=lambda e: (e["tipo"], e["id"])):
        linhas.append(f"| {e['credito']} | {e['tipo']} | {e['fonte']} | {e['licenca']} |")
    bloco = f"{MARCA_INI}\n" + "\n".join(linhas) + f"\n{MARCA_FIM}"
    if MARCA_INI in texto and MARCA_FIM in texto:
        texto = re.sub(re.escape(MARCA_INI) + r".*?" + re.escape(MARCA_FIM), lambda _: bloco, texto, flags=re.S)
    else:
        texto = texto.rstrip() + "\n\n## Músicas e efeitos (gerado automaticamente por `studio.ativos`)\n\n" + bloco + "\n"
    p.write_text(texto, encoding="utf-8")


def processar_faixa(sessao, item: dict, root: Path, tmp: Path) -> tuple[dict | None, str]:
    titulo = item["titulo"]
    info = commons_info(sessao, titulo)
    if info is None:
        alt = buscar_titulo(sessao, titulo.rsplit(".", 1)[0])
        info = commons_info(sessao, alt) if alt else None
    if info is None:
        return None, "arquivo não encontrado no Commons"
    if not licenca_permitida(info["licenca"], info["copyrighted"]):
        return None, f"licença não permitida ({info['licenca'] or 'ausente'})"
    if info["bytes"] and info["bytes"] > MAX_BYTES:
        return None, "arquivo grande demais"
    ext = Path(info["titulo"]).suffix or ".ogg"
    bruto = tmp / (item["id"] + ext)
    baixar(sessao, info["url"], bruto)
    destino = root / "assets" / "music" / f"{item['id']}.mp3"
    converter_mp3(bruto, destino)
    dur = ffprobe_duracao(destino)
    if dur < 30:
        destino.unlink(missing_ok=True)
        return None, f"faixa muito curta ({dur:.0f} s)"
    nome_pagina = "https://commons.wikimedia.org/wiki/File:" + requests.utils.quote(info["titulo"].replace(" ", "_"))
    return {"id": item["id"], "tipo": "musica", "arquivo": f"assets/music/{item['id']}.mp3", "humor": item["humor"],
            "duracao_s": round(dur, 1), "licenca": info["licenca"], "fonte": nome_pagina, "autor": info["autor"],
            "credito": f"{item['obra']} (Musopen, domínio público)", "sha256": sha256(destino), "origem": "commons"}, "ok"


def _dur_wav(p: Path) -> float:
    import wave
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()


def gerar_sintese(root: Path, itens: dict) -> int:
    n = 0
    for id_, (fn, kw, humor) in sintese.EFEITOS.items():
        arq = root / "assets" / "sfx" / f"{id_}.wav"
        sintese.salvar_wav(arq, fn(**kw))
        itens[id_] = {"id": id_, "tipo": "sfx", "arquivo": f"assets/sfx/{id_}.wav", "humor": humor,
                      "duracao_s": round(_dur_wav(arq), 2), "licenca": LIC_SINTESE,
                      "fonte": "studio/sintese.py", "autor": "Estúdio de Vídeos", "credito": f"Efeito {id_}",
                      "sha256": sha256(arq), "origem": "sintese"}
        n += 1
    if shutil.which("ffmpeg"):
        for id_, (tipo, humor) in sintese.CAMADAS.items():
            wav = root / "work" / f"{id_}.wav"
            sintese.salvar_wav(wav, sintese.camada(tipo))
            mp3 = root / "assets" / "music" / f"{id_}.mp3"
            converter_mp3(wav, mp3)
            itens[id_] = {"id": id_, "tipo": "camada", "arquivo": f"assets/music/{id_}.mp3", "humor": humor,
                          "duracao_s": round(ffprobe_duracao(mp3), 1), "licenca": LIC_SINTESE,
                          "fonte": "studio/sintese.py", "autor": "Estúdio de Vídeos",
                          "credito": f"Camada de ambiente {tipo}", "sha256": sha256(mp3), "origem": "sintese"}
            n += 1
    return n


def main(root: Path = ROOT) -> int:
    faltando = [b for b in ("ffmpeg", "ffprobe") if not shutil.which(b)]
    if faltando:
        print(f"❌ {', '.join(faltando)} não encontrado. No GitHub o workflow instala o ffmpeg; "
              "localmente, instale o ffmpeg e tente de novo.")
        return 2
    manifest = yaml.safe_load((root / "assets" / "music" / "manifest.yaml").read_text(encoding="utf-8"))["faixas"]
    itens = carregar_biblioteca(root)
    sessao = requests.Session()
    sessao.headers["User-Agent"] = UA
    tmp = root / "work" / "download"
    tmp.mkdir(parents=True, exist_ok=True)
    ok = 0
    for faixa in manifest:
        if faixa["id"] in itens and (root / itens[faixa["id"]]["arquivo"]).exists():
            print(f"↪️  {faixa['id']}: já existe", flush=True)
            ok += 1
            continue
        try:
            entrada, msg = processar_faixa(sessao, faixa, root, tmp)
        except Exception as e:  # noqa: BLE001
            entrada, msg = None, f"{type(e).__name__}: {e}"
        if entrada:
            itens[faixa["id"]] = entrada
            ok += 1
            print(f"✅ {faixa['id']}: {entrada['duracao_s']:.0f} s · {entrada['licenca']}", flush=True)
        else:
            print(f"❌ {faixa['id']}: {msg}", flush=True)
        time.sleep(0.5)
    n = gerar_sintese(root, itens)
    print(f"✅ {n} efeitos/camadas gerados por síntese")
    salvar_biblioteca(itens, root)
    atualizar_licencas(itens, root)
    shutil.rmtree(root / "work", ignore_errors=True)
    minimo = int(__import__("os").getenv("MIN_MUSICAS", "6") or 6)
    print(f"\nMúsicas livres: {ok}/{len(manifest)} · total na biblioteca: {len(itens)}")
    return 0 if ok >= minimo else 1


if __name__ == "__main__":
    sys.exit(main())
