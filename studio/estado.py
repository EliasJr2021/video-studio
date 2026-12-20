"""Estado por marca em state/<marca>.json: artigos usados e histórico de roteiros (variedade e antiplágio)."""
import json
from datetime import datetime, timezone
from pathlib import Path

from . import config

MAX_HIST = 60


def caminho(marca: str, root: Path = config.ROOT) -> Path:
    return root / "state" / f"{marca}.json"


def carregar(marca: str, root: Path = config.ROOT) -> dict:
    p = caminho(marca, root)
    base = {"versao": 1, "usados": [], "historico": []}
    if p.exists():
        base.update(json.loads(p.read_text(encoding="utf-8")))
    return base


def salvar(marca: str, estado: dict, root: Path = config.ROOT) -> None:
    p = caminho(marca, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    estado["historico"] = estado["historico"][-MAX_HIST:]
    p.write_text(json.dumps(estado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def registrar(estado: dict, slug: str, formula: dict, narracao: str) -> None:
    if slug not in estado["usados"]:
        estado["usados"].append(slug)
    estado["historico"].append({"slug": slug, "quando": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "arquetipo": formula["arquetipo"], "gancho": formula["gancho"],
                                "ritmo": formula["ritmo"], "tema_visual": formula["tema_visual"], "narracao": narracao})
