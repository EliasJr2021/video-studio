"""Diagnóstico do Estúdio: valida a configuração e cada credencial (sem gerar nada pago).

  python -m studio.doctor            # relatório; falha (código 1) só se a configuração for inválida
                                     # ou se uma credencial PRESENTE estiver errada
  python -m studio.doctor --strict   # também falha quando algo obrigatório estiver pendente
Status: OK · PENDENTE (ainda não configurado; esperado nas primeiras etapas) · FALHA
"""
import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass

import requests

from . import config

OK, PENDENTE, FALHA = "OK", "PENDENTE", "FALHA"
ICON = {OK: "✅", PENDENTE: "⏳", FALHA: "❌"}
UA = {"User-Agent": "VideoStudioDoctor/1.0"}
_VOZES: set[str] | None = None   # vozes pt-BR vistas pelo Google (preenchido por check_google_tts)


@dataclass
class Check:
    nome: str
    status: str
    detalhe: str = ""
    obrigatorio_agora: bool = False   # usado só com --strict


def _get(url: str, **kw):
    return requests.get(url, timeout=25, headers={**UA, **kw.pop("headers", {})}, **kw)


# ───────────────────────── verificações ─────────────────────────

def check_config() -> tuple[list[Check], dict, config.Studio | None]:
    out, brands, studio = [], {}, None
    try:
        studio = config.load_studio()
        out.append(Check("studio.yaml", OK, f"modelo Claude: {studio.modelo_claude}; vertical {studio.limites.vertical_min_s:.0f}–{studio.limites.vertical_max_s:.0f} s"))
    except Exception as e:  # noqa: BLE001
        out.append(Check("studio.yaml", FALHA, str(e)[:300]))
    try:
        brands = config.load_brands()
        out.append(Check("brands/*.yaml", OK, ", ".join(f"{b.nome} ({b.id})" for b in brands.values())))
    except Exception as e:  # noqa: BLE001
        out.append(Check("brands/*.yaml", FALHA, str(e)[:300]))
    for b in brands.values():
        faltam = [k for k, v in b.redes.model_dump().items() if not v]
        out.append(Check(f"{b.id}: contas", OK if not faltam else PENDENTE,
                         "todas as redes preenchidas" if not faltam else f"falta preencher: {', '.join(faltam)} (passo 2)"))
        out.append(Check(f"{b.id}: voz", OK if b.voz.nome else PENDENTE,
                         b.voz.nome or "voz ainda não escolhida (passo 3)"))
    return out, brands, studio


def check_anthropic() -> Check:
    key = config.secret("ANTHROPIC_API_KEY")
    if not key:
        return Check("Anthropic (Claude)", PENDENTE, "segredo ANTHROPIC_API_KEY ausente", True)
    try:
        r = _get("https://api.anthropic.com/v1/models", headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    except requests.RequestException as e:
        return Check("Anthropic (Claude)", FALHA, f"rede: {type(e).__name__}")
    if r.status_code == 200:
        return Check("Anthropic (Claude)", OK, "chave válida (listagem de modelos, sem custo)")
    return Check("Anthropic (Claude)", FALHA, f"HTTP {r.status_code}: chave inválida ou sem permissão")


def check_gemini(studio) -> Check:
    key = config.secret("GEMINI_API_KEY")
    if not key:
        return Check("Gemini (imagens)", PENDENTE, "segredo GEMINI_API_KEY ausente (opcional: há reserva gratuita)")
    try:
        r = _get("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key": key}, params={"pageSize": 200})
    except requests.RequestException as e:
        return Check("Gemini (imagens)", FALHA, f"rede: {type(e).__name__}")
    if r.status_code != 200:
        return Check("Gemini (imagens)", FALHA, f"HTTP {r.status_code}: chave inválida ou API desativada")
    nomes = {m.get("name", "").split("/")[-1] for m in r.json().get("models", [])}
    alvo = studio.imagens.modelo_gemini if studio else "gemini-nano-banana-2.1"
    if alvo in nomes:
        return Check("Gemini (imagens)", OK, f"chave válida; modelo {alvo} disponível")
    return Check("Gemini (imagens)", OK, f"chave válida, mas o modelo {alvo} não apareceu na lista; ajuste em studio.yaml (imagens.modelo_gemini)")


def check_cloudflare() -> Check:
    acc, tok = config.secret("CLOUDFLARE_ACCOUNT_ID"), config.secret("CLOUDFLARE_API_TOKEN")
    if not (acc and tok):
        return Check("Cloudflare (imagens reserva)", PENDENTE, "segredos CLOUDFLARE_ACCOUNT_ID/CLOUDFLARE_API_TOKEN ausentes (opcional)")
    try:
        r = _get("https://api.cloudflare.com/client/v4/user/tokens/verify", headers={"Authorization": f"Bearer {tok}"})
    except requests.RequestException as e:
        return Check("Cloudflare (imagens reserva)", FALHA, f"rede: {type(e).__name__}")
    if r.status_code == 200 and (r.json().get("result") or {}).get("status") == "active":
        return Check("Cloudflare (imagens reserva)", OK, "token ativo")
    return Check("Cloudflare (imagens reserva)", FALHA, f"HTTP {r.status_code}: token inválido ou inativo")


def check_google_tts() -> Check:
    raw = config.secret("GOOGLE_TTS_CREDENTIALS_JSON")
    if not raw:
        return Check("Google Text-to-Speech", PENDENTE, "segredo GOOGLE_TTS_CREDENTIALS_JSON ausente (passo 2)", True)
    try:
        info = json.loads(raw)
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/cloud-platform"])
        creds.refresh(Request())
    except Exception as e:  # noqa: BLE001
        return Check("Google Text-to-Speech", FALHA, f"credencial inválida: {type(e).__name__}")
    try:
        r = _get("https://texttospeech.googleapis.com/v1/voices", params={"languageCode": "pt-BR"},
                 headers={"Authorization": f"Bearer {creds.token}"})
    except requests.RequestException as e:
        return Check("Google Text-to-Speech", FALHA, f"rede: {type(e).__name__}")
    if r.status_code != 200:
        return Check("Google Text-to-Speech", FALHA, f"HTTP {r.status_code}: ative a API Cloud Text-to-Speech no projeto")
    global _VOZES
    vozes = [v["name"] for v in r.json().get("voices", [])]
    _VOZES = set(vozes)
    chirp = [v for v in vozes if "Chirp3-HD" in v]
    if chirp:
        return Check("Google Text-to-Speech", OK, f"{len(vozes)} vozes pt-BR; {len(chirp)} Chirp 3 HD (ex.: {chirp[0]})")
    return Check("Google Text-to-Speech", OK, f"{len(vozes)} vozes pt-BR, mas nenhuma Chirp 3 HD listada")


def check_voz_escolhida(brand) -> Check | None:
    if not brand.voz.nome:
        return None
    if _VOZES is None:
        return Check(f"{brand.id}: voz válida", PENDENTE, "não foi possível verificar (Google TTS não validado)")
    if brand.voz.nome in _VOZES:
        return Check(f"{brand.id}: voz válida", OK, f"{brand.voz.nome} existe no Google TTS")
    return Check(f"{brand.id}: voz válida", FALHA, f"{brand.voz.nome} não existe (veja o resumo das amostras de voz)")


def check_site(brand) -> Check:
    try:
        r = _get(f"{brand.site}/wp-json/wp/v2/posts", params={"per_page": 1, "_fields": "id"})
    except requests.RequestException as e:
        return Check(f"site {brand.id}", FALHA, f"rede: {type(e).__name__}")
    if r.status_code != 200:
        return Check(f"site {brand.id}", FALHA, f"HTTP {r.status_code} na API REST")
    return Check(f"site {brand.id}", OK, f"API REST acessível; {r.headers.get('X-WP-Total', '?')} posts")


def check_biblioteca() -> Check:
    from .ativos import carregar_biblioteca
    itens = carregar_biblioteca()
    if not itens:
        return Check("Biblioteca de ativos", PENDENTE, "vazia: rode Actions > Baixar ativos (passo 4)")
    tipos = {t: sum(1 for e in itens.values() if e["tipo"] == t) for t in ("musica", "camada", "sfx")}
    detalhe = f"{tipos['musica']} músicas livres, {tipos['camada']} camadas, {tipos['sfx']} efeitos"
    return Check("Biblioteca de ativos", OK if tipos["musica"] >= 6 else PENDENTE,
                 detalhe if tipos["musica"] >= 6 else detalhe + " (esperado: pelo menos 6 músicas)")


def check_ffmpeg() -> Check:
    exe = shutil.which("ffmpeg")
    if not exe or not shutil.which("ffprobe"):
        return Check("FFmpeg", PENDENTE, "não encontrado (os workflows instalam; localmente, instale o ffmpeg)")
    try:
        versao = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=15).stdout.splitlines()[0]
    except Exception as e:  # noqa: BLE001
        return Check("FFmpeg", FALHA, type(e).__name__)
    return Check("FFmpeg", OK, versao[:70])


def check_futuras() -> list[Check]:
    return [Check("YouTube (OAuth)", PENDENTE, "etapa futura (publicação)"),
            Check("TikTok (API)", PENDENTE, "etapa futura (publicação)"),
            Check("Instagram Reels (token)", PENDENTE, "reaproveita o token dos carrosséis; etapa futura")]


# ───────────────────────── execução ─────────────────────────

def run() -> list[Check]:
    global _VOZES
    _VOZES = None
    checks, brands, studio = check_config()
    checks += [check_anthropic(), check_gemini(studio), check_cloudflare(), check_google_tts()]
    checks += [c for c in (check_voz_escolhida(b) for b in brands.values()) if c]
    checks += [check_site(b) for b in brands.values()]
    checks.append(check_biblioteca())
    checks.append(check_ffmpeg())
    checks += check_futuras()
    return checks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="falha também se algo obrigatório estiver pendente")
    a = ap.parse_args(argv)
    checks = run()
    w = max(len(c.nome) for c in checks)
    for c in checks:
        print(f"{ICON[c.status]} {c.nome.ljust(w)}  {c.detalhe}", flush=True)
    falhas = [c for c in checks if c.status == FALHA]
    pend = [c for c in checks if c.status == PENDENTE and c.obrigatorio_agora]
    print(f"\nResumo: {sum(c.status == OK for c in checks)} ok · {sum(c.status == PENDENTE for c in checks)} pendentes · {len(falhas)} falhas")
    if falhas:
        return 1
    return 1 if (a.strict and pend) else 0


if __name__ == "__main__":
    sys.exit(main())
