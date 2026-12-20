"""Gera o roteiro do próximo vídeo vertical de uma marca.

  python -m studio.gerar_roteiro --marca pratikamente [--slug SLUG] [--registrar]
Saída: out/roteiros/<marca>/<slug>/roteiro.json e roteiro.md. Com --registrar, grava o artigo como usado em state/<marca>.json.
Código de saída: 0 = pronto; 3 = precisa de decisão humana (roteiro salvo mesmo assim); 1 = erro.
"""
import argparse
import json
import sys
from pathlib import Path

from . import config, estado, revisao, roteiro as rot, site, variedade

SAIDA = Path("out/roteiros")


def markdown(brand, artigo, r: rot.Roteiro, formula, rev, problemas, m) -> str:
    dur = r.palavras / brand.voz.palavras_por_s + 6
    linhas = [f"# Roteiro: {artigo['titulo']}", "",
              f"Marca: **{brand.nome}** · série: {r.serie} · fórmula: {formula['arquetipo']} / gancho {formula['gancho']} / ritmo {formula['ritmo']} / visual {formula['tema_visual']}",
              f"Narração: {r.palavras} palavras (alvo {m['palavras_alvo']}) · duração estimada ≈ {dur:.0f} s · {len(r.blocos)} blocos",
              f"Revisão: **{rev.veredito}** · sensibilidade {r.sensibilidade} · risco {r.risco.nivel}", ""]
    if problemas:
        linhas += ["Pendências da validação:", *[f"- {p}" for p in problemas], ""]
    if rev.motivos or rev.correcoes:
        linhas += ["Notas do revisor:", *[f"- {x}" for x in rev.motivos + rev.problemas_fidelidade + rev.correcoes], ""]
    linhas += ["## Valor original", *[f"- {v.tipo}: {v.descricao}" for v in r.valor_original], "", "## Blocos", ""]
    for i, b in enumerate(r.blocos, 1):
        linhas.append(f"**{i}. {b.funcao}** ({b.visual.tipo}, âncora: {b.visual.ancora or '-'}, tela: {b.visual.texto_tela or '-'})  ")
        linhas.append(f"{b.narracao}  ")
        linhas.append(f"_imagem: {b.visual.descricao_en}_\n")
    linhas += ["## Legenda", r.legenda, " ".join(r.hashtags)]
    return "\n".join(linhas)


def executar(marca: str, slug: str | None = None, registrar: bool = False, root: Path = config.ROOT, saida: Path = SAIDA) -> int:
    studio, brands = config.load_studio(root), config.load_brands(root)
    if marca not in brands:
        print(f"❌ marca desconhecida: {marca}")
        return 1
    brand = brands[marca]
    est = estado.carregar(marca, root)
    if slug:
        post = next((p for p in site.listar(brand) if p["slug"] == slug), None)
    else:
        post = site.proximo(brand, set(est["usados"]))
    if not post:
        print("Nada novo para produzir: fila em dia.")
        return 0
    artigo = site.conteudo(brand, post)
    if len(artigo["texto"]) < site.MIN_TEXTO:
        print(f"❌ texto do artigo insuficiente ({len(artigo['texto'])} caracteres): {post['link']}")
        return 1
    print(f"Artigo: {post['slug']} ({len(artigo['texto'])} caracteres)", flush=True)

    formula = variedade.escolher(est["historico"], semente=f"{marca}:{post['slug']}")
    m = rot.metas(brand, studio)
    r, problemas = rot.gerar(brand, studio, artigo, formula, est["historico"])
    rev = revisao.revisar(r, artigo, studio)
    for tentativa in range(3):
        if rev.veredito == "ok":
            break
        print(f"Revisão: {rev.veredito}; refazendo ({tentativa + 1}/3).", flush=True)
        fb = rev.correcoes + rev.problemas_fidelidade + rev.motivos
        r, problemas = rot.gerar(brand, studio, artigo, formula, est["historico"], feedback=fb, anterior=r)
        rev = revisao.revisar(r, artigo, studio)
    if rev.veredito != "ok":
        rev.veredito = "reter"
        rev.motivos.append("ainda havia pendências após as refações")
    humano = revisao.exige_humano(rev, r) or bool(problemas)

    pasta = saida / marca / post["slug"]
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "roteiro.json").write_text(json.dumps(
        {"marca": marca, "artigo": {k: artigo[k] for k in ("titulo", "link", "slug")}, "formula": formula,
         "revisao": rev.model_dump(), "pendencias": problemas, "exige_humano": humano, "roteiro": r.model_dump()},
        ensure_ascii=False, indent=1), encoding="utf-8")
    md = markdown(brand, artigo, r, formula, rev, problemas, m)
    (pasta / "roteiro.md").write_text(md, encoding="utf-8")
    print(md)
    if registrar:
        estado.registrar(est, post["slug"], formula, r.narracao)
        estado.salvar(marca, est, root)
    print(f"\nSalvo em {pasta}/ · palavras {r.palavras} · revisão {rev.veredito}" + (" · REQUER DECISÃO HUMANA" if humano else ""))
    return 3 if humano else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--marca", required=True)
    ap.add_argument("--slug")
    ap.add_argument("--registrar", action="store_true")
    a = ap.parse_args(argv)
    return executar(a.marca, a.slug, a.registrar)


if __name__ == "__main__":
    sys.exit(main())
