"""Passo 7: imagens de cada bloco + plano de cenas (cenas.json) nos tempos da narração.

  python -m studio.cenas --marca pratikamente --slug SLUG [--aprovado]
Lê producao/<marca>/<slug>/{roteiro.json,tempos.json}. Grava out/cenas/<marca>/<slug>/{img_01.jpg…,cenas.json,contato.jpg,relatorio.md}.
Código de saída: 0 ok; 2 roteiro exige decisão humana; 3 há imagens substituídas por cartão neutro (revise); 1 erro.
"""
import argparse
import io
import json
import shutil
import sys
import unicodedata
import re
from pathlib import Path

from PIL import Image, ImageDraw

from . import config, imagens

ABERTURA_S = 0.5
ENCERRAMENTO_S = 5.5          # abertura + encerramento = 6 s (fórmula do roteiro)
MOVIMENTOS = ["zoom_in", "pan_esquerda", "zoom_out", "pan_direita"]
ROTULO_IA = "Imagens geradas por IA"


def _norm(p: str) -> str:
    p = unicodedata.normalize("NFD", p.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in p if unicodedata.category(c) != "Mn"))


def tempo_ancora(ancora: str, palavras: list[dict], inicio: float) -> float:
    """Momento (s, relativo ao início do bloco) em que a âncora é dita; sem âncora, aparece logo no início."""
    alvo = _norm(ancora or "")
    if alvo:
        for p in palavras:
            if _norm(p["w"]) == alvo or alvo in _norm(p["w"]):
                return max(0.0, round(p["t0"] - inicio - 0.1, 3))
    return 0.0


def planejar(roteiro: dict, tempos: dict, nomes: list[str]) -> list[dict]:
    cenas = []
    for i, (b, t) in enumerate(zip(roteiro["blocos"], tempos["blocos"])):
        ini, fim = ABERTURA_S + t["inicio"], ABERTURA_S + t["fim"]
        if i == 0:
            ini = 0.0
        if i == len(roteiro["blocos"]) - 1:
            fim = tempos["duracao"] + ABERTURA_S      # o cartão de encerramento começa depois
        v = b["visual"]
        cenas.append({
            "i": i + 1, "funcao": b["funcao"], "inicio": round(ini, 3), "fim": round(fim, 3),
            "imagem": nomes[i], "movimento": MOVIMENTOS[i % len(MOVIMENTOS)],
            "tipo_visual": v["tipo"], "texto_tela": v.get("texto_tela", ""),
            "texto_tela_em": round(tempo_ancora(v.get("ancora", ""), t["palavras"], t["inicio"]), 3),
            "narracao": b["narracao"],
            "palavras": [{"w": p["w"], "t0": round(p["t0"] + ABERTURA_S, 3), "t1": round(p["t1"] + ABERTURA_S, 3)} for p in t["palavras"]],
        })
    return cenas


def contato(pasta: Path, nomes: list[str], marca_cor: str) -> None:
    cols, lw, lh = 7, 180, 320
    linhas = (len(nomes) + cols - 1) // cols
    folha = Image.new("RGB", (cols * lw, linhas * lh), marca_cor)
    for k, n in enumerate(nomes):
        im = Image.open(pasta / n).convert("RGB").resize((lw - 6, lh - 6))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 34, 24), fill="black")
        d.text((6, 6), str(k + 1), fill="white")
        folha.paste(im, ((k % cols) * lw + 3, (k // cols) * lh + 3))
    folha.save(pasta / "contato.jpg", quality=85)


def executar(marca: str, slug: str, aprovado: bool = False, root: Path = config.ROOT, saida: Path | None = None, provs: list | None = None) -> int:
    studio, brands = config.load_studio(root), config.load_brands(root)
    if marca not in brands:
        print(f"❌ marca desconhecida: {marca}")
        return 1
    brand = brands[marca]
    pr = root / "producao" / marca / slug
    tempos_arq = root / "out" / "narracao" / marca / slug / "tempos.json"     # da mesma execução, se houver
    if not tempos_arq.exists():
        tempos_arq = pr / "tempos.json"
    if not (pr / "roteiro.json").exists() or not tempos_arq.exists():
        print(f"❌ faltam roteiro.json/tempos.json em {pr}. Rode *Gerar roteiro* e *Gerar narração* antes.")
        return 1
    dados = json.loads((pr / "roteiro.json").read_text(encoding="utf-8"))
    tempos = json.loads(tempos_arq.read_text(encoding="utf-8"))
    if dados.get("exige_humano") and not aprovado:
        print("⏸️ O roteiro exige decisão humana. Rode de novo com 'aprovado' marcado depois de revisar.")
        return 2
    roteiro = dados["roteiro"]
    if len(roteiro["blocos"]) != len(tempos["blocos"]):
        print("❌ roteiro e tempos têm números de blocos diferentes; gere a narração de novo.")
        return 1
    estilo = dados["formula"]["tema_visual"]
    sensivel = roteiro.get("sensibilidade") in ("media", "alta")
    provs = provs if provs is not None else imagens.provedores(studio)
    if not provs:
        print("❌ nenhum provedor de imagens com credenciais (GEMINI_API_KEY ou CLOUDFLARE_*).")
        return 1
    pasta = (saida or root / "out" / "cenas") / marca / slug
    pasta.mkdir(parents=True, exist_ok=True)
    cache = pr / "imagens"                      # imagens já aprovadas numa execução anterior (evita gastar de novo)
    if cache.is_dir():
        for f in cache.glob("img_*"):
            if not (pasta / f.name).exists():
                shutil.copy(f, pasta / f.name)
    orc = imagens.Orcamento(studio, root)
    nomes, meta, total = [], [], 0.0
    for i, b in enumerate(roteiro["blocos"], 1):
        nome = f"img_{i:02d}.jpg"
        arq = pasta / nome
        desc = b["visual"]["descricao_en"]
        if arq.exists() and (pasta / f"img_{i:02d}.json").exists():       # reaproveita em reexecuções
            m = json.loads((pasta / f"img_{i:02d}.json").read_text(encoding="utf-8"))
            print(f"[{i}/{len(roteiro['blocos'])}] reaproveitada ({m['provedor']})", flush=True)
        else:
            r = imagens.gerar_imagem(desc, estilo, brand, studio, provs, orc, sensivel, tipo=b["visual"]["tipo"])
            arq.write_bytes(r.pop("jpeg"))
            m = r
            (pasta / f"img_{i:02d}.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
            total += m["custo"]
            print(f"[{i}/{len(roteiro['blocos'])}] {m['provedor'] or 'PLACEHOLDER'} · {m['tentativas']} tentativa(s)"
                  + (f" · {m['motivo']}" if m["placeholder"] else ""), flush=True)
        nomes.append(nome)
        meta.append(m)
    orc.salvar()
    cenas = planejar(roteiro, tempos, nomes)
    for c, m in zip(cenas, meta):
        c["imagem_provedor"], c["imagem_placeholder"], c["imagem_descricao"] = m["provedor"], m["placeholder"], m.get("descricao_curta", "")
    plano = {"marca": marca, "slug": slug, "titulo": dados["artigo"]["titulo"], "link_artigo": dados["artigo"].get("link", ""),
             "formato": {"largura": 1080, "altura": 1920, "fps": 30}, "abertura_s": ABERTURA_S,
             "audio_duracao_s": tempos["duracao"], "tema_visual": estilo, "cores": brand.tema.model_dump(),
             "rotulo_ia": {"texto": ROTULO_IA, "sempre_visivel": True},
             "encerramento": {"inicio": round(ABERTURA_S + tempos["duracao"], 3), "fim": round(ABERTURA_S + tempos["duracao"] + ENCERRAMENTO_S, 3),
                              "texto_marca": brand.nome, "site": brand.site, "rotulo_ia": ROTULO_IA},
             "duracao_total_s": round(ABERTURA_S + tempos["duracao"] + ENCERRAMENTO_S, 3),
             "legenda": roteiro["legenda"], "hashtags": roteiro["hashtags"], "cenas": cenas}
    (pasta / "cenas.json").write_text(json.dumps(plano, ensure_ascii=False, indent=1), encoding="utf-8")
    contato(pasta, nomes, brand.tema.cor_fundo)
    placeholders = [c["i"] for c in cenas if c["imagem_placeholder"]]
    por = {}
    for m in meta:
        k = m["provedor"] or "placeholder"
        por[k] = por.get(k, 0) + 1
    rel = [f"# Cenas: {plano['titulo']}", "",
           f"Duração total do vídeo: **{plano['duracao_total_s']:.1f} s** · {len(cenas)} cenas · estilo {estilo}",
           "Imagens por origem: " + ", ".join(f"{k} {v}" for k, v in por.items()),
           f"Custo estimado desta execução: US$ {total:.2f} · gasto hoje US$ {orc.gasto_dia():.2f} · no mês US$ {orc.gasto_mes():.2f}"]
    if placeholders:
        rel.append(f"⚠️ Cartão neutro nas cenas {placeholders} (nenhuma imagem aprovada). Revise ou rode de novo.")
    (pasta / "relatorio.md").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel))
    return 3 if placeholders else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--marca", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--aprovado", action="store_true")
    a = ap.parse_args(argv)
    return executar(a.marca, a.slug, a.aprovado)


if __name__ == "__main__":
    sys.exit(main())
