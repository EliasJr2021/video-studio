"""Passo 9a: controle de qualidade do vídeo pronto (técnico, conteúdo e visual por Claude).

  python -m studio.qc --marca pratikamente --slug SLUG [--sem-visual]
Lê out/video/<marca>/<slug>/{video.mp4,quadros/}, out/cenas/.../cenas.json e producao/<marca>/<slug>/roteiro.json.
Grava out/video/<marca>/<slug>/qc.json e qc.md. Saída: 0 = sem falhas (pode haver avisos); 4 = há falha (não vai para aprovação).
"""
import argparse
import base64
import json
import re
import subprocess
import sys
from pathlib import Path

from . import config, llm

OK, AVISO, FALHA = "ok", "aviso", "falha"
ICONE = {OK: "✅", AVISO: "⚠️", FALHA: "❌"}
VISUAL_SCHEMA = {"type": "object", "properties": {
    "legendas_legiveis": {"type": "boolean"}, "texto_cortado_ou_fora_da_tela": {"type": "boolean"},
    "imagem_problematica": {"type": "boolean"}, "observacoes": {"type": "array", "items": {"type": "string"}}},
    "required": ["legendas_legiveis", "texto_cortado_ou_fora_da_tela", "imagem_problematica", "observacoes"]}


def sonda(video: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)], capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s["codec_type"] == "video"), {})
    a = next((s for s in d.get("streams", []) if s["codec_type"] == "audio"), {})
    num, den = (v.get("r_frame_rate") or "0/1").split("/")
    return {"largura": v.get("width"), "altura": v.get("height"), "fps": float(num) / float(den or 1), "vcodec": v.get("codec_name"),
            "acodec": a.get("codec_name"), "duracao": float(d.get("format", {}).get("duration", 0)), "tamanho": int(d.get("format", {}).get("size", 0))}


def loudness(video: Path) -> float | None:
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(video), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", r.stderr)
    return float(m[-1]) if m else None


def silencios(video: Path, minimo: float = 1.8) -> list[tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(video), "-af", f"silencedetect=noise=-38dB:d={minimo}", "-f", "null", "-"], capture_output=True, text=True)
    ini = [float(x) for x in re.findall(r"silence_start: (-?\d+(?:\.\d+)?)", r.stderr)]
    fim = [float(x) for x in re.findall(r"silence_end: (-?\d+(?:\.\d+)?)", r.stderr)]
    return list(zip(ini, fim + [float("inf")] * (len(ini) - len(fim))))


def checar_tecnico(video: Path, studio: config.Studio, sonda_=None, lufs=None, sil=None) -> list[dict]:
    lim, out = studio.limites, []
    s = sonda_ or sonda(video)
    add = lambda id_, nivel, msg: out.append({"id": id_, "nivel": nivel, "msg": msg})
    add("resolucao", OK if (s["largura"], s["altura"]) == (1080, 1920) else FALHA, f"{s['largura']}x{s['altura']} (esperado 1080x1920)")
    add("fps", OK if abs(s["fps"] - 30) < 0.5 else AVISO, f"{s['fps']:.1f} fps")
    add("codec", OK if (s["vcodec"], s["acodec"]) == ("h264", "aac") else FALHA, f"{s['vcodec']}/{s['acodec']}")
    d = s["duracao"]
    add("duracao", OK if lim.vertical_min_s <= d <= lim.vertical_max_s else FALHA,
        f"{d:.1f} s (janela {lim.vertical_min_s:.0f}–{lim.vertical_max_s:.0f} s; TikTok só remunera acima de 60 s)")
    add("tamanho", OK if s["tamanho"] < 250e6 else FALHA, f"{s['tamanho'] / 1e6:.1f} MB")
    l = loudness(video) if lufs is None else lufs
    add("volume", OK if l is not None and -16 <= l <= -12 else AVISO, f"{l} LUFS (alvo −14)" if l is not None else "não medido")
    sl = silencios(video) if sil is None else sil
    longos = [f"{a:.0f}s" for a, _ in sl if 0.6 < a < d - 6.0]
    add("silencios", OK if not longos else AVISO, "sem silêncios longos" if not longos else f"silêncio de 1,8 s ou mais em {', '.join(longos)}")
    return out


def checar_conteudo(roteiro: dict, plano: dict, studio: config.Studio) -> list[dict]:
    out = []
    add = lambda id_, nivel, msg: out.append({"id": id_, "nivel": nivel, "msg": msg})
    add("rotulo_ia", OK if plano.get("rotulo_ia", {}).get("sempre_visivel") and studio.conformidade.rotulos_ia_obrigatorios else FALHA,
        "rótulo de IA sempre visível e cartão final com aviso")
    ph = [c["i"] for c in plano["cenas"] if c.get("imagem_placeholder")]
    add("imagens", OK if not ph else AVISO, "todas as imagens aprovadas pela checagem visual" if not ph else f"cartão neutro nas cenas {ph}")
    rev = roteiro.get("revisao", {})
    add("revisao_roteiro", OK if rev.get("veredito") == "ok" and not roteiro.get("pendencias") else AVISO,
        f"revisão independente: {rev.get('veredito', '?')}" + (f"; pendências: {len(roteiro['pendencias'])}" if roteiro.get("pendencias") else ""))
    add("tema_sensivel", AVISO if roteiro.get("exige_humano") else OK,
        "tema sensível: leia com atenção antes de aprovar" if roteiro.get("exige_humano") else "sem marca de tema sensível")
    add("criancas", OK if not studio.conformidade.feito_para_criancas else FALHA, "marcado como não feito para crianças (conteúdo geral)")
    add("musica_ia", OK if not studio.conformidade.musica_gerada_por_ia else FALHA, "música livre (CC0/domínio público) ou camada sintetizada por código; nenhuma gerada por IA generativa")
    return out


def _bloco_img(caminho: Path) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(caminho.read_bytes()).decode()}}


def checar_visual(quadros: list[Path], studio: config.Studio) -> list[dict]:
    if not quadros:
        return [{"id": "visual", "nivel": AVISO, "msg": "sem quadros de amostra para a checagem visual"}]
    texto = ("Estes são quadros de um vídeo vertical 9:16 (1080x1920) para TikTok/Shorts. Confira: as legendas (texto grande branco com destaque colorido, "
             "no terço inferior) estão legíveis e dentro da tela? Algum texto está cortado, sobreposto de forma ruim ou fora da tela? Alguma imagem tem "
             "defeito grave, texto ilegível desenhado, pessoa real reconhecível ou conteúdo gráfico? O rótulo pequeno 'Imagens geradas por IA' no topo é esperado. "
             "Registre com a ferramenta `registrar_visual`.")
    try:
        res = llm.call_tool("Você é um revisor de qualidade de vídeo. Responda só pela ferramenta.",
                            [{"type": "text", "text": texto}] + [_bloco_img(q) for q in quadros[:7]], "registrar_visual",
                            "Registra a avaliação visual.", VISUAL_SCHEMA, modelo=studio.modelo_claude, max_tokens=1200)
    except Exception as e:  # noqa: BLE001
        return [{"id": "visual", "nivel": AVISO, "msg": f"checagem visual indisponível ({type(e).__name__}); confira os quadros à mão"}]
    obs = "; ".join(res.get("observacoes", []))[:300]
    return [
        {"id": "legendas", "nivel": OK if res["legendas_legiveis"] else AVISO, "msg": "legendas legíveis" if res["legendas_legiveis"] else f"legendas com problema. {obs}"},
        {"id": "texto_cortado", "nivel": OK if not res["texto_cortado_ou_fora_da_tela"] else AVISO, "msg": "nenhum texto cortado" if not res["texto_cortado_ou_fora_da_tela"] else f"texto cortado ou fora da tela. {obs}"},
        {"id": "imagens_visual", "nivel": OK if not res["imagem_problematica"] else FALHA, "msg": "imagens sem defeitos graves" if not res["imagem_problematica"] else f"imagem problemática. {obs}"},
    ]


def veredito(itens: list[dict]) -> str:
    if any(i["nivel"] == FALHA for i in itens):
        return "reprovado"
    return "revisar" if any(i["nivel"] == AVISO for i in itens) else "aprovado_auto"


def markdown(itens: list[dict], ver: str) -> str:
    cab = {"reprovado": "❌ **Reprovado** (não segue para aprovação)", "revisar": "⚠️ **Há avisos**: olhe antes de aprovar", "aprovado_auto": "✅ **Passou em todas as checagens**"}[ver]
    return cab + "\n\n" + "\n".join(f"- {ICONE[i['nivel']]} **{i['id']}**: {i['msg']}" for i in itens) + "\n"


def executar(marca: str, slug: str, visual: bool = True, root: Path = config.ROOT, base: Path | None = None) -> int:
    studio = config.load_studio(root)
    base = base or root / "out"
    pv = base / "video" / marca / slug
    if not (pv / "video.mp4").exists():
        print(f"❌ {pv / 'video.mp4'} não existe. Rode *Produzir vídeo* antes.")
        return 1
    plano = json.loads((base / "cenas" / marca / slug / "cenas.json").read_text(encoding="utf-8"))
    roteiro = json.loads((root / "producao" / marca / slug / "roteiro.json").read_text(encoding="utf-8"))
    itens = checar_tecnico(pv / "video.mp4", studio) + checar_conteudo(roteiro, plano, studio)
    if visual:
        itens += checar_visual(sorted((pv / "quadros").glob("*.jpg")), studio)
    ver = veredito(itens)
    (pv / "qc.json").write_text(json.dumps({"veredito": ver, "itens": itens}, ensure_ascii=False, indent=1), encoding="utf-8")
    md = markdown(itens, ver)
    (pv / "qc.md").write_text(md, encoding="utf-8")
    print(md)
    return 4 if ver == "reprovado" else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--marca", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--sem-visual", action="store_true")
    a = ap.parse_args(argv)
    return executar(a.marca, a.slug, not a.sem_visual)


if __name__ == "__main__":
    sys.exit(main())
