"""Roteiro do vídeo vertical: modelos, validação (tamanho, antiplágio, variedade, frases proibidas) e geração com o Claude."""
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from . import antiplagio, config, llm, variedade

PROMPTS = config.ROOT / "prompts"
PROIBIDAS = [r"\bhoje\b", r"\bontem\b", r"esta semana", r"inscreva", r"deixe (seu|o) like", r"sininho", r"\bcurta (o|esse|este)\b"]
FUNCOES = ["gancho", "promessa", "corpo", "virada", "fecho"]
TIPOS_VISUAL = ["imagem", "linha_do_tempo", "mapa", "contador", "comparacao", "titulo", "lista", "citacao"]


class Visual(BaseModel):
    tipo: Literal["imagem", "linha_do_tempo", "mapa", "contador", "comparacao", "titulo", "lista", "citacao"]
    descricao_en: str = Field(max_length=300)
    texto_tela: str = Field(default="", max_length=60)
    ancora: str = Field(default="", max_length=40)


class Bloco(BaseModel):
    funcao: Literal["gancho", "promessa", "corpo", "virada", "fecho"]
    narracao: str = Field(min_length=10, max_length=260)
    visual: Visual


class Original(BaseModel):
    tipo: str = Field(max_length=40)
    descricao: str = Field(max_length=300)


class Risco(BaseModel):
    nivel: Literal["baixo", "medio", "alto"]
    motivos: list[str] = []


class Citacao(BaseModel):
    texto: str = Field(max_length=160)
    fonte: str = Field(max_length=120)


class Roteiro(BaseModel):
    serie: str = Field(max_length=80)
    blocos: list[Bloco] = Field(min_length=8, max_length=24)
    valor_original: list[Original] = Field(min_length=1)
    sensibilidade: Literal["baixa", "media", "alta"]
    risco: Risco
    legenda: str = Field(max_length=200)
    hashtags: list[str] = Field(default=[], max_length=10)
    citacoes: list[Citacao] = []

    @property
    def narracao(self) -> str:
        return " ".join(b.narracao.strip() for b in self.blocos)

    @property
    def palavras(self) -> int:
        return len(self.narracao.split())


SCHEMA = {
    "type": "object",
    "properties": {
        "serie": {"type": "string"},
        "blocos": {"type": "array", "items": {"type": "object", "properties": {
            "funcao": {"type": "string", "enum": FUNCOES},
            "narracao": {"type": "string"},
            "visual": {"type": "object", "properties": {
                "tipo": {"type": "string", "enum": TIPOS_VISUAL},
                "descricao_en": {"type": "string"},
                "texto_tela": {"type": "string"},
                "ancora": {"type": "string"}}, "required": ["tipo", "descricao_en", "texto_tela", "ancora"]}},
            "required": ["funcao", "narracao", "visual"]}},
        "valor_original": {"type": "array", "items": {"type": "object", "properties": {
            "tipo": {"type": "string"}, "descricao": {"type": "string"}}, "required": ["tipo", "descricao"]}},
        "sensibilidade": {"type": "string", "enum": ["baixa", "media", "alta"]},
        "risco": {"type": "object", "properties": {"nivel": {"type": "string", "enum": ["baixo", "medio", "alto"]},
                                                    "motivos": {"type": "array", "items": {"type": "string"}}},
                  "required": ["nivel", "motivos"]},
        "legenda": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "citacoes": {"type": "array", "items": {"type": "object", "properties": {
            "texto": {"type": "string"}, "fonte": {"type": "string"}}, "required": ["texto", "fonte"]}},
    },
    "required": ["serie", "blocos", "valor_original", "sensibilidade", "risco", "legenda", "hashtags"],
}


def preencher(texto: str, **vars) -> str:
    for k, v in vars.items():
        texto = texto.replace(f"[[{k}]]", str(v))
    return texto


def metas(brand: config.Brand, studio: config.Studio) -> dict:
    alvo = studio.limites.vertical_alvo_s
    palavras = round(brand.voz.palavras_por_s * (alvo - 6))
    return {"alvo": alvo, "palavras_alvo": palavras, "palavras_min": round(palavras * 0.9), "palavras_max": round(palavras * 1.1),
            "blocos_min": 13, "blocos_max": 17}


def validar(r: Roteiro, brand: config.Brand, studio: config.Studio, artigo: str, historico: list[dict]) -> list[str]:
    m, problemas = metas(brand, studio), []
    if not m["palavras_min"] <= r.palavras <= m["palavras_max"]:
        problemas.append(f"narração com {r.palavras} palavras; o necessário é de {m['palavras_min']} a {m['palavras_max']}")
    if not m["blocos_min"] <= len(r.blocos) <= m["blocos_max"]:
        problemas.append(f"{len(r.blocos)} blocos; o necessário é de {m['blocos_min']} a {m['blocos_max']}")
    funcoes = [b.funcao for b in r.blocos]
    if funcoes[0] != "gancho" or funcoes[-1] != "fecho" or funcoes.count("gancho") != 1:
        problemas.append("o primeiro bloco deve ser o único `gancho` e o último deve ser o `fecho`")
    if len(r.blocos[0].narracao.split()) > 16:
        problemas.append("o gancho deve ter até 14 palavras (máximo tolerado: 16)")
    curtos = [i + 1 for i, b in enumerate(r.blocos) if not 6 <= len(b.narracao.split()) <= 20]
    if curtos:
        problemas.append(f"blocos com tamanho fora de 8 a 16 palavras (tolerância 6 a 20): {curtos}")
    texto = r.narracao.lower()
    for padrao in PROIBIDAS:
        if re.search(padrao, texto):
            problemas.append(f"expressão proibida na narração (padrão: {padrao})")
    for c in r.citacoes:
        if len(c.texto.split()) > 15:
            problemas.append("citação com mais de 15 palavras")
    sobre = antiplagio.sobreposicao(r.narracao, artigo)
    if sobre > studio.limites.sobreposicao_max:
        ex = "; ".join(antiplagio.trechos_copiados(r.narracao, artigo))
        problemas.append(f"{sobre:.0%} da narração repete sequências do artigo (máximo {studio.limites.sobreposicao_max:.0%}); reescreva com palavras próprias. Exemplos: {ex}")
    sim, quem = variedade.mais_parecido(r.narracao, historico)
    if sim > variedade.LIMITE_SIMILARIDADE:
        problemas.append(f"roteiro {sim:.0%} parecido com o vídeo anterior '{quem}'; mude a estrutura e as palavras")
    return problemas


def _prompts(brand, studio, formula, artigo, feedback, anterior=None):
    m = metas(brand, studio)
    comuns = dict(nome=brand.nome, site=brand.site, tom=brand.tom or "claro e fiel ao artigo", alvo=int(m["alvo"]))
    sistema = preencher((PROMPTS / "roteiro_sistema.md").read_text(encoding="utf-8"), **comuns)
    fb = ("\n\nCORREÇÕES OBRIGATÓRIAS da tentativa anterior:\n" + "\n".join(f"- {f}" for f in feedback)) if feedback else ""
    if feedback and anterior is not None:
        fb += ("\n\nROTEIRO ANTERIOR (reaproveite-o: altere SOMENTE o necessário para cumprir as correções e mantenha o restante igual):\n"
               + json.dumps(anterior.model_dump(), ensure_ascii=False))
    tarefa = preencher((PROMPTS / "roteiro_vertical.md").read_text(encoding="utf-8"),
                       arquetipo=formula["arquetipo"], arquetipo_desc=variedade.ARQUETIPOS[formula["arquetipo"]],
                       gancho=formula["gancho"], gancho_desc=variedade.GANCHOS[formula["gancho"]],
                       ritmo=formula["ritmo"], ritmo_desc=variedade.RITMOS[formula["ritmo"]],
                       series="; ".join(brand.series), feedback=fb,
                       **{k: v for k, v in m.items() if k.startswith(("palavras", "blocos"))})
    usuario = f"{tarefa}\n\n<artigo titulo=\"{artigo['titulo']}\" url=\"{artigo['link']}\">\n{artigo['texto']}\n</artigo>"
    return sistema, usuario


def gerar(brand, studio, artigo: dict, formula: dict, historico: list[dict], feedback: list[str] | None = None,
          tentativas: int = 3, anterior=None) -> tuple[Roteiro, list[str]]:
    """Gera o roteiro e repete (com as correções) até passar na validação. Devolve (roteiro, problemas restantes)."""
    feedback, ultimo = list(feedback or []), anterior
    for _ in range(tentativas):
        sistema, usuario = _prompts(brand, studio, formula, artigo, feedback, ultimo)
        dados = llm.call_tool(sistema, usuario, "registrar_roteiro", "Registra o roteiro do vídeo vertical.", SCHEMA,
                              modelo=studio.modelo_claude)
        try:
            roteiro = Roteiro.model_validate(dados)
        except Exception as e:  # noqa: BLE001
            feedback = [f"formato inválido: {str(e)[:300]}"]
            continue
        ultimo = roteiro
        problemas = validar(roteiro, brand, studio, artigo["texto"], historico)
        if not problemas:
            return roteiro, []
        feedback = problemas
    if ultimo is None:
        raise RuntimeError("não foi possível obter um roteiro válido: " + "; ".join(feedback))
    return ultimo, feedback
