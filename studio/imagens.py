"""Imagens por bloco: Gemini (principal) e Cloudflare FLUX (reserva), checagem por visão e controle de orçamento."""
import base64
import io
import json
import time
from datetime import date
from pathlib import Path

import requests
from PIL import Image, ImageDraw

from . import config, llm

PROMPTS = config.ROOT / "prompts"
LARGURA, ALTURA = 1080, 1920
CUSTO = {"gemini": 0.04, "cloudflare": 0.001}   # estimativa por imagem (US$)

ESTILOS = {
    "gravura": "Detailed vintage engraving / etching style, fine cross-hatching, sepia and ink tones, antique book illustration.",
    "aquarela": "Soft watercolor illustration, gentle washes, visible paper texture, muted natural colors.",
    "editorial_flat": "Modern editorial flat illustration, clean geometric shapes, limited bold palette, subtle grain.",
    "noir": "Cinematic film-noir illustration, high contrast, deep shadows, moody single-source light.",
    "vitral": "Stained-glass inspired illustration, bold dark outlines, luminous jewel colors.",
    "blueprint": "Technical blueprint / schematic illustration, white and cyan line work on deep blue, precise drafting feel.",
}

QA_SCHEMA = {"type": "object", "properties": {
    "aprovada": {"type": "boolean"}, "problemas": {"type": "array", "items": {"type": "string"}},
    "descricao_curta": {"type": "string"}}, "required": ["aprovada", "problemas", "descricao_curta"]}


class ProviderError(RuntimeError):
    def __init__(self, msg, fatal=False, blocked=False):
        super().__init__(msg)
        self.fatal, self.blocked = fatal, blocked


class Gemini:
    name = "gemini"

    def __init__(self, modelo: str):
        self.modelo = modelo

    def available(self) -> bool:
        return bool(config.secret("GEMINI_API_KEY"))

    def generate(self, prompt: str, seed: int | None = None) -> bytes:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.modelo}:generateContent"
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": "9:16"}}}
        headers = {"x-goog-api-key": config.secret("GEMINI_API_KEY"), "Content-Type": "application/json"}
        r = None
        for tentativa in range(3):
            r = requests.post(url, headers=headers, json=body, timeout=180)
            if r.status_code == 400 and "imageConfig" in r.text:
                body["generationConfig"].pop("imageConfig", None)
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(4 * (tentativa + 1))
                continue
            break
        if r.status_code in (401, 403, 404):
            raise ProviderError(f"gemini HTTP {r.status_code}: {r.text[:200]}", fatal=True)
        if r.status_code != 200:
            raise ProviderError(f"gemini HTTP {r.status_code}: {r.text[:200]}")
        for cand in r.json().get("candidates", []):
            for part in (cand.get("content") or {}).get("parts", []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    return base64.b64decode(inline["data"])
        raise ProviderError("gemini não devolveu imagem", blocked=True)


class Cloudflare:
    name = "cloudflare"

    def available(self) -> bool:
        return bool(config.secret("CLOUDFLARE_ACCOUNT_ID") and config.secret("CLOUDFLARE_API_TOKEN"))

    def generate(self, prompt: str, seed: int | None = None) -> bytes:
        url = (f"https://api.cloudflare.com/client/v4/accounts/{config.secret('CLOUDFLARE_ACCOUNT_ID')}"
               "/ai/run/@cf/black-forest-labs/flux-1-schnell")
        r = None
        for tentativa in range(3):
            r = requests.post(url, headers={"Authorization": f"Bearer {config.secret('CLOUDFLARE_API_TOKEN')}"},
                              json={"prompt": prompt[:2000], "steps": 6, **({"seed": seed} if seed is not None else {})}, timeout=120)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(4 * (tentativa + 1))
                continue
            break
        if r.status_code in (401, 403, 404):
            raise ProviderError(f"cloudflare HTTP {r.status_code}: {r.text[:200]}", fatal=True)
        if r.status_code != 200:
            raise ProviderError(f"cloudflare HTTP {r.status_code}: {r.text[:200]}")
        img = (r.json().get("result") or {}).get("image")
        if not img:
            raise ProviderError("cloudflare não devolveu imagem", blocked=True)
        return base64.b64decode(img)


def provedores(studio: config.Studio) -> list:
    out = []
    for nome in studio.imagens.provedores:
        p = Gemini(studio.imagens.modelo_gemini) if nome == "gemini" else Cloudflare()
        if p.available():
            out.append(p)
        else:
            print(f"[imagens] provedor {nome} sem credenciais; ignorado.", flush=True)
    return out


# ───────── orçamento ─────────
class Orcamento:
    def __init__(self, studio: config.Studio, root: Path):
        self.arq = root / "state" / "gastos.json"
        self.dia_max, self.mes_max = studio.limites.orcamento_dia_usd, studio.limites.orcamento_mensal_usd
        self.dados = json.loads(self.arq.read_text(encoding="utf-8")) if self.arq.exists() else {"dias": {}}

    def gasto_dia(self) -> float:
        return self.dados["dias"].get(date.today().isoformat(), 0.0)

    def gasto_mes(self) -> float:
        pref = date.today().strftime("%Y-%m")
        return sum(v for k, v in self.dados["dias"].items() if k.startswith(pref))

    def pode(self, custo: float) -> bool:
        return self.gasto_dia() + custo <= self.dia_max and self.gasto_mes() + custo <= self.mes_max

    def gastar(self, custo: float) -> None:
        d = date.today().isoformat()
        self.dados["dias"][d] = round(self.dados["dias"].get(d, 0.0) + custo, 4)

    def salvar(self) -> None:
        self.arq.parent.mkdir(parents=True, exist_ok=True)
        self.dados["dias"] = dict(sorted(self.dados["dias"].items())[-62:])
        self.arq.write_text(json.dumps(self.dados, indent=1) + "\n", encoding="utf-8")


# ───────── prompt, formato e checagem ─────────
ABSTRATOS = {"mapa", "lista", "linha_do_tempo", "comparacao", "titulo"}


def prompt_imagem(estilo: str, cores: str, descricao: str, sensivel: bool, feedback: list[str] | None = None, tipo: str = "imagem") -> str:
    simb = (" Depict the topic symbolically and without graphic content: landscapes, objects, documents, maps or silhouettes seen from afar."
            if sensivel else "")
    if tipo in ABSTRATOS:
        simb += (" This is only a decorative background for text that will be added later: keep it atmospheric and simple, "
                 "with NO map labels, NO place names, NO charts, NO numbers, NO writing of any kind, and no fine details that could look like letters.")
    fb = (" Fix these problems found in the previous attempt: " + "; ".join(feedback) + ".") if feedback else ""
    return (f"{ESTILOS.get(estilo, estilo)} Color mood: {cores}.\n\nScene: {descricao}.{simb}\n\n"
            "Strict rules: vertical 9:16 composition with ONE clear main subject placed in the central area and empty space at the top and bottom; "
            "absolutely no text, letters, numbers, captions, logos, watermarks or user-interface elements; "
            "no identifiable real people (faces only generic or from afar); no graphic violence, gore, nudity or hateful symbols." + fb)


def para_vertical(raw: bytes) -> bytes:
    """Recorte central para 9:16 e reamostragem para 1080x1920 (JPEG)."""
    im = Image.open(io.BytesIO(raw))
    im.load()
    if min(im.size) < 400:
        raise ProviderError(f"imagem muito pequena ({im.size})")
    im = im.convert("RGB")
    alvo = LARGURA / ALTURA
    w, h = im.size
    if w / h > alvo:
        nw = int(h * alvo)
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w / alvo)
        im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    im = im.resize((LARGURA, ALTURA), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _bloco_imagem(jpeg: bytes) -> dict:
    im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    im.thumbnail((768, 768))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def checar(descricao: str, jpeg: bytes, studio: config.Studio) -> tuple[bool, list[str], str]:
    """Claude confere a imagem. Se a checagem em si falhar, NÃO aprova (vai para o próximo provedor/placeholder)."""
    try:
        texto = (PROMPTS / "imagem_qa.md").read_text(encoding="utf-8") + f"\n\n<briefing>\n{descricao}\n</briefing>"
        res = llm.call_tool("Você é um revisor visual rigoroso. Responda só pela ferramenta.",
                            [{"type": "text", "text": texto}, _bloco_imagem(jpeg)], "registrar_imagem",
                            "Registra a avaliação da imagem.", QA_SCHEMA, modelo=studio.modelo_claude, max_tokens=1200)
        return bool(res.get("aprovada")), list(res.get("problemas", [])), str(res.get("descricao_curta", ""))
    except Exception as e:  # noqa: BLE001
        return False, [f"checagem indisponível ({type(e).__name__})"], ""


def placeholder(brand: config.Brand, rotulo: str) -> bytes:
    """Cartão neutro com as cores da marca (quando nenhuma imagem aprovada foi obtida)."""
    im = Image.new("RGB", (LARGURA, ALTURA), brand.tema.cor_fundo)
    d = ImageDraw.Draw(im)
    d.ellipse((140, 560, 940, 1360), outline=brand.tema.cor_primaria, width=10)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def gerar_imagem(descricao: str, estilo: str, brand: config.Brand, studio: config.Studio, provs: list, orc: Orcamento,
                 sensivel: bool, tentativas_por_provedor: int = 3, tipo: str = "imagem") -> dict:
    """Devolve {jpeg, provedor, descricao_curta, custo, tentativas, placeholder, motivo}."""
    cores = f"background {brand.tema.cor_fundo}, accent {brand.tema.cor_primaria}"
    gasto, n = 0.0, 0
    ultimo = ""
    for prov in list(provs):
        feedback: list[str] = []
        custo = CUSTO[prov.name]
        for _ in range(tentativas_por_provedor):
            if not orc.pode(custo):
                return {"jpeg": placeholder(brand, descricao), "provedor": None, "descricao_curta": "", "custo": gasto,
                        "tentativas": n, "placeholder": True, "motivo": "orçamento esgotado"}
            n += 1
            try:
                raw = prov.generate(prompt_imagem(estilo, cores, descricao, sensivel, feedback, tipo), seed=1000 * n + len(descricao))
                orc.gastar(custo)
                gasto += custo
                jpeg = para_vertical(raw)
            except ProviderError as e:
                ultimo = str(e)
                print(f"[imagens] {prov.name}: {e}", flush=True)
                if e.fatal:
                    print(f"[imagens] {prov.name} desativado nesta execução (erro de credencial/permissão).", flush=True)
                    provs.remove(prov)
                    break
                feedback = ["the previous generation was blocked or invalid; use a simpler, safer composition"]
                continue
            ok, problemas, curta = checar(descricao, jpeg, studio)
            if ok:
                return {"jpeg": jpeg, "provedor": prov.name, "descricao_curta": curta, "custo": gasto,
                        "tentativas": n, "placeholder": False, "motivo": ""}
            ultimo = "; ".join(problemas)[:200]
            feedback = problemas
    return {"jpeg": placeholder(brand, descricao), "provedor": None, "descricao_curta": "", "custo": gasto,
            "tentativas": n, "placeholder": True, "motivo": ultimo or "sem provedores disponíveis"}
