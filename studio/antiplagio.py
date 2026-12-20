"""Antiplágio interno: quanto do roteiro repete, palavra por palavra, sequências do artigo-fonte."""
import re

N = 8


def tokens(texto: str) -> list[str]:
    return re.findall(r"[\wÀ-ÿ]+", texto.lower())


def _grams(tk: list[str], n: int) -> list[tuple]:
    return [tuple(tk[i:i + n]) for i in range(len(tk) - n + 1)]


def sobreposicao(roteiro: str, artigo: str, n: int = N) -> float:
    """Fração das sequências de n palavras do roteiro que aparecem iguais no artigo (0 a 1)."""
    g = _grams(tokens(roteiro), n)
    if not g:
        return 0.0
    base = set(_grams(tokens(artigo), n))
    return sum(1 for x in g if x in base) / len(g)


def trechos_copiados(roteiro: str, artigo: str, n: int = N, maximo: int = 3) -> list[str]:
    base = set(_grams(tokens(artigo), n))
    achados = []
    for x in _grams(tokens(roteiro), n):
        if x in base:
            achados.append(" ".join(x))
        if len(achados) >= maximo:
            break
    return achados
