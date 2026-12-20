"""Leitura dos artigos dos sites (WordPress): fila do mais antigo para o mais novo e texto limpo via API REST."""
import html
import socket
import re
import unicodedata

import requests
from bs4 import BeautifulSoup

from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import Brand


def diagnostico_rede(host: str) -> str:
    try:
        ips = sorted({i[4][0] for i in socket.getaddrinfo(host, 443)})
    except OSError as e:
        return f"DNS de {host} falhou: {e}"
    return f"{host} resolve para: {', '.join(ips)}"


def forcar_ipv4() -> None:
    """Os runners do GitHub não têm rota IPv6; se o site publica AAAA, a conexão falha com 'Network is unreachable'."""
    import urllib3.util.connection as c
    c.allowed_gai_family = lambda: socket.AF_INET


def nova_sessao() -> requests.Session:
    """Sessão com novas tentativas (rede instável do runner) e User-Agent identificado."""
    forcar_ipv4()
    s = requests.Session()
    r = Retry(total=6, connect=6, read=3, backoff_factor=3, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=None)
    s.mount("https://", HTTPAdapter(max_retries=r))
    s.mount("http://", HTTPAdapter(max_retries=r))
    s.headers["User-Agent"] = "video-studio/1.0 (+leitura dos próprios sites)"
    return s

UA = {"User-Agent": "VideoStudioBot/1.0 (+https://github.com/EliasJr2021/video-studio)"}
MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\s*(?:º|°|o)?[\s-]+de[\s-]+(" + "|".join(MESES) + r")(?![a-z])", re.I)
NUM_RE = re.compile(r"(?<!\d)(\d{1,2})[-/_.](\d{1,2})(?!\d)")
JUNK = ("olá, mundo", "ola, mundo", "hello world", "página de exemplo", "exemplo de página")
MIN_TEXTO = 1500


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def parse_data(titulo: str, slug: str) -> tuple[int, int] | None:
    slug_n = slug.replace("_", "-")
    for texto in (_sem_acento(titulo).lower(), _sem_acento(slug_n.replace("-", " ")).lower()):
        m = DATE_RE.search(texto)
        if m and 1 <= int(m.group(1)) <= 31:
            return int(m.group(1)), MESES.index(m.group(2).lower()) + 1
    for texto in (slug_n, titulo):
        m = NUM_RE.search(texto)
        if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
            return int(m.group(1)), int(m.group(2))
    return None


def elegivel(brand: Brand, titulo: str, slug: str) -> bool:
    if not slug or any(j in titulo.lower() for j in JUNK):
        return False
    return parse_data(titulo, slug) is not None if brand.selecao == "datas" else True


def listar(brand: Brand, sessao=None) -> list[dict]:
    s = sessao or nova_sessao()
    s.headers.update(UA)
    posts, pagina = [], 1
    while True:
        try:
            r = s.get(f"{brand.site}/wp-json/wp/v2/posts", timeout=40, params={
                "per_page": 100, "page": pagina, "orderby": "date", "order": "asc", "_fields": "id,date_gmt,slug,link,title"})
        except requests.ConnectionError:
            print("❌ sem conexão com o site. " + diagnostico_rede(brand.site.split("//")[-1].split("/")[0]), flush=True)
            raise
        if r.status_code == 400:
            break
        r.raise_for_status()
        for p in r.json():
            posts.append({"id": p["id"], "data": p["date_gmt"], "slug": p["slug"], "link": p["link"],
                          "titulo": html.unescape(p["title"]["rendered"])})
        if pagina >= int(r.headers.get("X-WP-TotalPages", pagina)):
            break
        pagina += 1
    return [p for p in posts if elegivel(brand, p["titulo"], p["slug"])]


def proximo(brand: Brand, usados: set[str], sessao=None) -> dict | None:
    return next((p for p in listar(brand, sessao) if p["slug"] not in usados), None)


def html_para_texto(markup: str) -> str:
    raiz = BeautifulSoup(markup, "html.parser")
    for t in raiz.find_all(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
        t.decompose()
    linhas, vistos = [], set()
    for el in raiz.find_all(["h1", "h2", "h3", "h4", "p", "li", "tr"]):
        txt = (" | ".join(c.get_text(" ", strip=True) for c in el.find_all(["th", "td"])) if el.name == "tr"
               else el.get_text(" ", strip=True))
        if not txt or txt in vistos:
            continue
        vistos.add(txt)
        linhas.append(f"\n## {txt}" if el.name in ("h1", "h2", "h3", "h4") else (f"- {txt}" if el.name == "li" else txt))
    return "\n".join(linhas)[:40000]


def conteudo(brand: Brand, post: dict, sessao=None) -> dict:
    s = sessao or nova_sessao()
    s.headers.update(UA)
    r = s.get(f"{brand.site}/wp-json/wp/v2/posts/{post['id']}", timeout=40, params={"_fields": "id,content,yoast_head_json"})
    r.raise_for_status()
    dados = r.json()
    texto = html_para_texto(dados["content"]["rendered"])
    capa = ((dados.get("yoast_head_json") or {}).get("og_image") or [{}])[0].get("url")
    return {"titulo": post["titulo"], "link": post["link"], "slug": post["slug"], "texto": texto, "capa_url": capa}
