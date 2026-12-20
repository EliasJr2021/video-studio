"""Variedade: arquétipos, ganchos, ritmos e temas visuais rotativos, e similaridade com os roteiros recentes."""
import random

from . import antiplagio

ARQUETIPOS = {
    "misterio": "abre com uma pergunta sem resposta e revela pistas em ordem crescente de surpresa",
    "explicacao": "explica passo a passo, do simples ao surpreendente",
    "mito_ou_fato": "confronta uma crença comum com o que o artigo sustenta",
    "linha_do_tempo": "conta em ordem cronológica, marcando datas e consequências",
    "comparacao": "compara duas coisas, épocas ou ideias e destaca o contraste",
    "perguntas_respostas": "organiza o vídeo em três perguntas que o público faria e as responde",
    "lista": "apresenta de 3 a 5 itens numerados, do menos ao mais impressionante",
    "personagem": "conta pelo ponto de vista de uma pessoa ou grupo envolvido",
    "causa_consequencia": "parte do efeito visível e volta às causas",
    "e_se": "explora o que muda se um fato do artigo fosse diferente, sem inventar fatos",
}
GANCHOS = {
    "pergunta": "pergunta direta e específica",
    "numero": "um número ou data surpreendente do artigo",
    "contradicao": "uma contradição aparente",
    "cena": "uma cena curta e concreta do artigo",
    "mito": "uma crença comum que será testada",
    "promessa": "a promessa clara do que será revelado",
    "comparacao": "um contraste inesperado",
    "segredo": "o detalhe que quase ninguém conhece (apenas se o artigo o sustentar)",
}
RITMOS = {"rapido": "frases muito curtas, uma ideia por bloco", "medio": "frases curtas com um respiro por bloco",
          "contemplativo": "frases um pouco mais longas, tom reflexivo", "escalonado": "começa calmo e acelera até a virada"}
TEMAS_VISUAIS = ["gravura", "aquarela", "editorial_flat", "noir", "vitral", "blueprint"]
JANELA = 6                 # quantas escolhas recentes evitar
LIMITE_SIMILARIDADE = 0.35


def _evitar(historico: list[dict], chave: str, n: int = JANELA) -> set[str]:
    return {h[chave] for h in historico[-n:] if chave in h}


def escolher(historico: list[dict], semente: str) -> dict:
    """Escolha determinística (mesma semente, mesmo resultado) evitando repetir o que saiu nos últimos vídeos."""
    rng = random.Random(semente)

    def pick(catalogo, chave):
        opcoes = sorted(catalogo)
        livres = [o for o in opcoes if o not in _evitar(historico, chave)] or opcoes
        return rng.choice(livres)
    return {"arquetipo": pick(ARQUETIPOS, "arquetipo"), "gancho": pick(GANCHOS, "gancho"),
            "ritmo": pick(RITMOS, "ritmo"), "tema_visual": pick(TEMAS_VISUAIS, "tema_visual")}


def similaridade(a: str, b: str, n: int = 3) -> float:
    """Jaccard de trigramas de palavras (0 a 1)."""
    ga, gb = set(antiplagio._grams(antiplagio.tokens(a), n)), set(antiplagio._grams(antiplagio.tokens(b), n))
    return len(ga & gb) / len(ga | gb) if ga and gb else 0.0


def mais_parecido(texto: str, historico: list[dict], ultimos: int = 20) -> tuple[float, str]:
    melhor = (0.0, "")
    for h in historico[-ultimos:]:
        s = similaridade(texto, h.get("narracao", ""))
        if s > melhor[0]:
            melhor = (s, h.get("slug", ""))
    return melhor
