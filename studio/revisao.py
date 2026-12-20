"""Revisão independente do roteiro (segunda chamada ao Claude, comparando com o artigo)."""
from typing import Literal

from pydantic import BaseModel

from . import config, llm
from .roteiro import PROMPTS, Roteiro

SCHEMA = {
    "type": "object",
    "properties": {
        "veredito": {"type": "string", "enum": ["ok", "ajustar", "reter"]},
        "motivos": {"type": "array", "items": {"type": "string"}},
        "problemas_fidelidade": {"type": "array", "items": {"type": "string"}},
        "correcoes": {"type": "array", "items": {"type": "string"}},
        "tema_sensivel": {"type": "boolean"},
    },
    "required": ["veredito", "motivos", "problemas_fidelidade", "correcoes", "tema_sensivel"],
}


class Revisao(BaseModel):
    veredito: Literal["ok", "ajustar", "reter"]
    motivos: list[str] = []
    problemas_fidelidade: list[str] = []
    correcoes: list[str] = []
    tema_sensivel: bool = False


def revisar(roteiro: Roteiro, artigo: dict, studio: config.Studio) -> Revisao:
    texto = ((PROMPTS / "revisao_roteiro.md").read_text(encoding="utf-8")
             + f"\n\n<artigo titulo=\"{artigo['titulo']}\">\n{artigo['texto']}\n</artigo>\n\n<roteiro>\n{roteiro.model_dump_json(indent=1)}\n</roteiro>")
    dados = llm.call_tool("Você é um revisor editorial rigoroso. Responda só pela ferramenta.", texto, "registrar_revisao",
                          "Registra o resultado da revisão.", SCHEMA, modelo=studio.modelo_claude, max_tokens=2500)
    rev = Revisao.model_validate(dados)
    # Temas que exigem revisão humana sempre, mesmo se o revisor disse "ok".
    if rev.veredito == "ok" and (rev.tema_sensivel or roteiro.sensibilidade == "alta"):
        rev.motivos.append("tema sensível: revisão humana obrigatória")
    return rev


def exige_humano(rev: Revisao, roteiro: Roteiro) -> bool:
    return rev.veredito == "reter" or rev.tema_sensivel or roteiro.sensibilidade == "alta" or roteiro.risco.nivel == "alto"
