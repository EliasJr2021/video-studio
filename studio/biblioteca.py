"""Consulta à biblioteca de ativos (assets/library.json): escolha de música por marca/humor sem repetir as recentes."""
import random

from . import config
from .ativos import carregar_biblioteca


def todos(root=config.ROOT) -> list[dict]:
    return list(carregar_biblioteca(root).values())


def musicas(humor: str | None = None, min_s: float = 0.0, incluir_camadas: bool = True, root=config.ROOT) -> list[dict]:
    tipos = {"musica", "camada"} if incluir_camadas else {"musica"}
    return [e for e in todos(root) if e["tipo"] in tipos and e["duracao_s"] >= min_s and (humor is None or humor in e["humor"])]


def escolher_musica(humor: str, semente: str, recentes: tuple[str, ...] = (), min_s: float = 0.0, root=config.ROOT) -> dict | None:
    """Escolha determinística (mesma semente, mesmo resultado), evitando as faixas usadas recentemente."""
    candidatas = sorted(musicas(humor, min_s, root=root), key=lambda e: e["id"])
    if not candidatas:
        candidatas = sorted(musicas(None, min_s, root=root), key=lambda e: e["id"])
    livres = [e for e in candidatas if e["id"] not in recentes] or candidatas
    return random.Random(semente).choice(livres) if livres else None


def efeito(nome: str, root=config.ROOT) -> dict | None:
    return next((e for e in todos(root) if e["tipo"] == "sfx" and e["id"] == nome), None)


def creditos(usados: list[dict]) -> str:
    """Texto de crédito para a descrição do vídeo (cortesia pedida pela Musopen)."""
    linhas = sorted({f"Música: {e['credito']}" for e in usados if e["tipo"] == "musica"})
    return "\n".join(linhas)
