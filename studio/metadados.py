"""Título, descrição, etiquetas e campos de conformidade de cada plataforma (publicacao.json)."""
import re

AVISO_IA = "Roteiro baseado em artigo do nosso site; narração e imagens geradas por inteligência artificial."


def titulo_curto(plano: dict, limite: int = 70) -> str:
    primeira = re.split(r"(?<=[?!.])\s", plano["legenda"].strip())[0]
    t = primeira if 20 <= len(primeira) <= limite else plano["titulo"]
    return t if len(t) <= limite else t[: limite - 1].rsplit(" ", 1)[0] + "…"


def montar(plano: dict, brand, credito_musica: str = "") -> dict:
    hashtags = [h if h.startswith("#") else f"#{h}" for h in plano["hashtags"]][:8]
    titulo = titulo_curto(plano)
    link = plano.get("link_artigo", "")
    corpo = plano["legenda"].strip()
    descricao = "\n\n".join(p for p in [
        corpo, f"Leia o artigo completo: {link}" if link else "", AVISO_IA, credito_musica, " ".join(hashtags)] if p)
    tags = [h.lstrip("#") for h in hashtags]
    return {
        "marca": plano["marca"], "slug": plano["slug"], "titulo": titulo, "descricao": descricao, "hashtags": hashtags,
        "youtube": {"title": titulo, "description": descricao, "tags": tags, "categoryId": "27", "privacyStatus": "private",
                    "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True, "shorts": True},
        "tiktok": {"caption": (corpo + "\n" + " ".join(hashtags))[:2200], "privacy_level": "SELF_ONLY", "is_aigc": True,
                   "disable_comment": False, "disable_duet": False, "disable_stitch": False},
        "instagram": {"caption": (descricao)[:2200], "share_to_feed": True},
    }
