"""Configuração do Estúdio: studio.yaml (global) + brands/*.yaml (uma por marca) + segredos por variável de ambiente."""
import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parent.parent
DIAS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
COR = re.compile(r"^#[0-9a-fA-F]{6}$")

# Segredos esperados (nome -> para que serve). Só existem como variáveis de ambiente / Actions secrets.
SEGREDOS = {
    "ANTHROPIC_API_KEY": "roteiros, revisão e checagem por visão (Claude)",
    "GEMINI_API_KEY": "imagens (Nano Banana 2.1); exige faturamento ativo",
    "CLOUDFLARE_ACCOUNT_ID": "imagens de reserva (FLUX schnell)",
    "CLOUDFLARE_API_TOKEN": "imagens de reserva (FLUX schnell)",
    "GOOGLE_TTS_CREDENTIALS_JSON": "narração: conteúdo do JSON da conta de serviço do Google Cloud",
}


class Cadencia(BaseModel):
    vertical_por_dia: int = Field(1, ge=0, le=3)
    longos_por_semana: int = Field(2, ge=0, le=7)
    horario_vertical: str = "12:00"
    horario_longo: str = "18:00"
    dias_longos: list[str] = ["tue", "sat"]
    fuso: str = "America/Recife"

    @field_validator("horario_vertical", "horario_longo")
    @classmethod
    def _hhmm(cls, v):
        if not HHMM.match(v):
            raise ValueError(f"horário inválido: {v!r} (use HH:MM)")
        return v

    @field_validator("dias_longos")
    @classmethod
    def _dias(cls, v):
        bad = [d for d in v if d not in DIAS]
        if bad:
            raise ValueError(f"dias inválidos: {bad}")
        return v

    @model_validator(mode="after")
    def _coerente(self):
        if len(self.dias_longos) < self.longos_por_semana:
            raise ValueError("dias_longos tem menos dias que longos_por_semana")
        return self


class Redes(BaseModel):
    instagram: str = ""
    youtube: str = ""
    tiktok: str = ""


class Voz(BaseModel):
    provedor: Literal["google", "azure"] = "google"
    nome: str = ""
    velocidade: float = Field(1.0, ge=0.8, le=1.2)
    palavras_por_s: float = Field(2.5, ge=1.5, le=3.5)   # calibrado no passo 6


class Tema(BaseModel):
    cor_primaria: str
    cor_fundo: str
    cor_texto: str
    fonte_titulo: str = "Anton-Regular.ttf"
    fonte_texto: str = "Lato-Regular.ttf"

    @field_validator("cor_primaria", "cor_fundo", "cor_texto")
    @classmethod
    def _cor(cls, v):
        if not COR.match(v):
            raise ValueError(f"cor inválida: {v!r} (use #RRGGBB)")
        return v


class Brand(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    nome: str
    site: str = Field(pattern=r"^https://[^/\s]+$")
    idioma: Literal["pt-BR"] = "pt-BR"
    selecao: Literal["datas", "artigos"] = "artigos"   # datas: só páginas de data (História em Dia)
    tom: str = ""
    redes: Redes = Redes()
    voz: Voz = Voz()
    cadencia: Cadencia = Cadencia()
    tema: Tema
    series: list[str] = Field(min_length=1)
    temas_sensiveis: list[str] = []


class Limites(BaseModel):
    vertical_min_s: float = 65.0
    vertical_alvo_s: float = 75.0
    vertical_max_s: float = 88.0
    longo_min_s: float = 510.0
    longo_max_s: float = 600.0
    sobreposicao_max: float = Field(0.20, gt=0, le=0.5)
    orcamento_mensal_usd: float = Field(110.0, gt=0)
    orcamento_dia_usd: float = Field(4.0, gt=0)

    @model_validator(mode="after")
    def _janelas(self):
        if not (60.0 < self.vertical_min_s <= self.vertical_alvo_s <= self.vertical_max_s <= 90.0):
            raise ValueError("vertical: use 60 < min <= alvo <= max <= 90 s (TikTok exige mais de 60 s; Reels até 90 s)")
        if not (480.0 <= self.longo_min_s <= self.longo_max_s):
            raise ValueError("longo: mínimo de 8:00 (480 s) para anúncios no meio do vídeo")
        return self


class Imagens(BaseModel):
    provedores: list[Literal["gemini", "cloudflare"]] = ["gemini", "cloudflare"]
    modelo_gemini: str = "gemini-nano-banana-2.1"


class Conformidade(BaseModel):
    rotulos_ia_obrigatorios: bool = True
    feito_para_criancas: bool = False
    musica_gerada_por_ia: bool = False
    revisao_humana_sempre: list[str] = []

    @model_validator(mode="after")
    def _travas(self):
        if not self.rotulos_ia_obrigatorios:
            raise ValueError("rotulos_ia_obrigatorios não pode ser desligado")
        if self.musica_gerada_por_ia:
            raise ValueError("musica_gerada_por_ia deve ser false (política do YouTube de dez/2026)")
        return self


class Studio(BaseModel):
    modelo_claude: str = "claude-sonnet-5-5"
    limites: Limites = Limites()
    imagens: Imagens = Imagens()
    conformidade: Conformidade = Conformidade()


def _yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_studio(root: Path = ROOT) -> Studio:
    s = Studio.model_validate(_yaml(root / "studio.yaml"))
    if os.getenv("CLAUDE_MODEL"):
        s.modelo_claude = os.environ["CLAUDE_MODEL"]
    return s


def load_brands(root: Path = ROOT) -> dict[str, Brand]:
    brands = {}
    for p in sorted((root / "brands").glob("*.yaml")):
        b = Brand.model_validate(_yaml(p))
        if b.id != p.stem:
            raise ValueError(f"{p.name}: o campo id ({b.id}) deve ser igual ao nome do arquivo ({p.stem})")
        brands[b.id] = b
    if not brands:
        raise ValueError("nenhuma marca encontrada em brands/")
    return brands


def secret(name: str) -> str:
    return os.getenv(name, "").strip()
