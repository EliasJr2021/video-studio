import pytest

from studio import config, site

HIST = config.load_brands()["historia"]
PRAT = config.load_brands()["pratikamente"]


@pytest.mark.parametrize("titulo,slug,esperado", [
    ("x", "fatos-historicos-incriveis-em-14-12", (14, 12)), ("x", "fatos_historicos_incriveis_em_22_03", (22, 3)),
    ("x", "3-de-abril-na-historia", (3, 4)), ("Fatos de 1º de janeiro", "y", (1, 1)),
    ("Sobre nós", "sobre", None), ("Top 10 de 2026", "top-10-de-2026", None)])
def test_parse_data(titulo, slug, esperado):
    assert site.parse_data(titulo, slug) == esperado


def test_eligibility_by_brand():
    assert site.elegivel(HIST, "x", "fatos-em-14-12") and not site.elegivel(HIST, "Triângulo das Bermudas", "o-enigma")
    assert site.elegivel(PRAT, "Triângulo das Bermudas", "o-enigma") and not site.elegivel(PRAT, "Olá, mundo!", "ola-mundo")


class Resp:
    def __init__(self, payload, status=200, headers=None):
        self._p, self.status_code, self.headers = payload, status, headers or {}

    def json(self):
        return self._p

    def raise_for_status(self):
        pass


class Sessao:
    headers = {}

    def __init__(self, posts):
        self.posts = posts

    def get(self, url, params=None, **k):
        if url.endswith("/posts"):
            if params["page"] > 1:
                return Resp([], 400)
            return Resp(self.posts, 200, {"X-WP-TotalPages": "1"})
        return Resp({"content": {"rendered": "<h2>Título</h2><p>Texto um.</p><ul><li>item</li></ul>"},
                     "yoast_head_json": {"og_image": [{"url": "https://x/capa.jpg"}]}})


def post(i, slug, titulo):
    return {"id": i, "date_gmt": f"2026-01-0{i}", "slug": slug, "link": f"https://x/{slug}/", "title": {"rendered": titulo}}


def test_queue_order_and_used():
    s = Sessao([post(1, "ola-mundo", "Olá, mundo!"), post(2, "a", "Artigo A"), post(3, "b", "Artigo B")])
    assert [p["slug"] for p in site.listar(PRAT, s)] == ["a", "b"]
    assert site.proximo(PRAT, set(), s)["slug"] == "a" and site.proximo(PRAT, {"a"}, s)["slug"] == "b"
    assert site.proximo(PRAT, {"a", "b"}, s) is None


def test_content_extraction():
    c = site.conteudo(PRAT, {"id": 2, "titulo": "A", "link": "https://x/a/", "slug": "a"}, Sessao([]))
    assert "## Título" in c["texto"] and "Texto um." in c["texto"] and "- item" in c["texto"] and c["capa_url"] == "https://x/capa.jpg"
