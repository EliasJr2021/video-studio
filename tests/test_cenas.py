import io
import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from studio import cenas, config, imagens, llm

ROOT = Path(__file__).resolve().parent.parent


def png(w=1024, h=1024, cor="red") -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (w, h), cor).save(b, "PNG")
    return b.getvalue()


class Prov:
    def __init__(self, nome, falhas=0, bytes_=None):
        self.name, self.falhas, self.chamadas, self.bytes_ = nome, falhas, 0, bytes_ or png()

    def available(self): return True

    def generate(self, prompt, seed=None):
        self.chamadas += 1
        if self.chamadas <= self.falhas:
            raise imagens.ProviderError("bloqueada", blocked=True)
        return self.bytes_


def qa(ok=True):
    return lambda *a, **k: {"aprovada": ok, "problemas": [] if ok else ["texto legível na imagem"], "descricao_curta": "cena"}


@pytest.fixture
def amb(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "brands", tmp_path / "brands")
    shutil.copy(ROOT / "studio.yaml", tmp_path / "studio.yaml")
    pr = tmp_path / "producao/pratikamente/a1"
    pr.mkdir(parents=True)
    n = 4
    blocos = [{"funcao": ["gancho", "corpo", "corpo", "fecho"][i], "narracao": f"fala {i} dos navios",
               "visual": {"tipo": "imagem", "descricao_en": f"scene {i}", "texto_tela": f"T{i}", "ancora": "navios"}} for i in range(n)]
    (pr / "roteiro.json").write_text(json.dumps({"artigo": {"titulo": "A1", "link": "x"}, "exige_humano": False,
        "formula": {"tema_visual": "blueprint"}, "roteiro": {"sensibilidade": "media", "legenda": "l", "hashtags": ["#a"], "blocos": blocos}}))
    tb = []
    for i in range(n):
        t0 = i * 5.0
        tb.append({"i": i + 1, "inicio": t0, "fim": t0 + 5.0, "palavras": [{"w": w, "t0": t0 + 1 + k * 0.5, "t1": t0 + 1.4 + k * 0.5} for k, w in enumerate(["fala", str(i), "dos", "navios"])]})
    (pr / "tempos.json").write_text(json.dumps({"duracao": 20.0, "blocos": tb}))
    return tmp_path


def test_para_vertical_formato():
    jpg = imagens.para_vertical(png(1024, 1024))
    assert Image.open(io.BytesIO(jpg)).size == (1080, 1920)
    with pytest.raises(imagens.ProviderError):
        imagens.para_vertical(png(100, 100))


def test_fluxo_completo(amb, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", qa(True))
    assert cenas.executar("pratikamente", "a1", root=amb, saida=amb / "o", provs=[Prov("gemini")]) == 0
    pl = json.loads((amb / "o/pratikamente/a1/cenas.json").read_text())
    assert len(pl["cenas"]) == 4 and pl["cenas"][0]["inicio"] == 0.0
    assert pl["duracao_total_s"] == pytest.approx(0.5 + 20 + 5.5)
    assert pl["cenas"][1]["texto_tela_em"] == pytest.approx(1 + 3 * 0.5 - 0.1)   # âncora "navios"
    assert pl["cenas"][-1]["fim"] == pytest.approx(20.5)
    assert pl["rotulo_ia"]["sempre_visivel"] and (amb / "o/pratikamente/a1/contato.jpg").exists()
    assert json.loads((amb / "state/gastos.json").read_text())["dias"]


def test_qa_reprova_e_cai_no_reserva(amb, monkeypatch):
    respostas = iter([False] * 3 + [True] * 20)
    monkeypatch.setattr(llm, "call_tool", lambda *a, **k: {"aprovada": next(respostas), "problemas": ["texto"], "descricao_curta": "c"})
    g, c = Prov("gemini"), Prov("cloudflare")
    assert cenas.executar("pratikamente", "a1", root=amb, saida=amb / "o", provs=[g, c]) == 0
    assert g.chamadas >= 3 and c.chamadas >= 1


def test_placeholder_quando_tudo_reprova(amb, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", qa(False))
    assert cenas.executar("pratikamente", "a1", root=amb, saida=amb / "o", provs=[Prov("gemini")]) == 3
    pl = json.loads((amb / "o/pratikamente/a1/cenas.json").read_text())
    assert all(c["imagem_placeholder"] for c in pl["cenas"])


def test_orcamento_bloqueia(amb, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", qa(True))
    (amb / "state").mkdir()
    from datetime import date
    (amb / "state/gastos.json").write_text(json.dumps({"dias": {date.today().isoformat(): 3.99}}))
    assert cenas.executar("pratikamente", "a1", root=amb, saida=amb / "o", provs=[Prov("gemini")]) == 3
    r = (amb / "o/pratikamente/a1/relatorio.md").read_text()
    assert "Cartão neutro" in r


def test_provedor_fatal_e_desativado(amb, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", qa(True))

    class Ruim(Prov):
        def generate(self, prompt, seed=None):
            self.chamadas += 1
            raise imagens.ProviderError("403", fatal=True)
    ruim, bom = Ruim("gemini"), Prov("cloudflare")
    assert cenas.executar("pratikamente", "a1", root=amb, saida=amb / "o", provs=[ruim, bom]) == 0
    assert ruim.chamadas == 1 and bom.chamadas == 4


def test_prompt_abstrato_para_mapa():
    p = imagens.prompt_imagem("blueprint", "x", "map of the atlantic", False, tipo="mapa")
    assert "NO map labels" in p and "NO map labels" not in imagens.prompt_imagem("blueprint", "x", "a ship", False)


def test_bloqueia_sem_tempos_e_humano(amb):
    (amb / "producao/pratikamente/a1/tempos.json").unlink()
    assert cenas.executar("pratikamente", "a1", root=amb, saida=amb / "o", provs=[Prov("gemini")]) == 1
