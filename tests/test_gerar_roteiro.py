import json
import shutil
from pathlib import Path

import pytest

from studio import config, estado, gerar_roteiro, llm, site
from tests.fakes import FakeClaude, artigo_texto, revisao_dict, roteiro_dict

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "brands", tmp_path / "brands")
    shutil.copytree(ROOT / "prompts", tmp_path / "prompts")
    shutil.copy(ROOT / "studio.yaml", tmp_path / "studio.yaml")
    monkeypatch.setattr(site, "listar", lambda brand, sessao=None: [{"id": 1, "data": "d", "slug": "artigo-1", "link": "https://x/a/", "titulo": "Artigo 1"}])
    monkeypatch.setattr(site, "conteudo", lambda brand, post, sessao=None: {"titulo": "Artigo 1", "link": "https://x/a/", "slug": "artigo-1", "texto": artigo_texto(), "capa_url": None})
    return tmp_path


def run(tmp_path, **kw):
    return gerar_roteiro.executar("pratikamente", root=tmp_path, saida=tmp_path / "out", **kw)


def test_end_to_end_ok_and_register(ambiente, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(roteiros=[roteiro_dict()], revisoes=[revisao_dict()]))
    assert run(ambiente, registrar=True) == 0
    pasta = ambiente / "out/roteiros" if False else ambiente / "out/pratikamente/artigo-1"
    dados = json.loads((pasta / "roteiro.json").read_text(encoding="utf-8"))
    assert dados["exige_humano"] is False and dados["roteiro"]["blocos"][0]["funcao"] == "gancho" and dados["formula"]["arquetipo"]
    assert "Roteiro: Artigo 1" in (pasta / "roteiro.md").read_text(encoding="utf-8")
    est = estado.carregar("pratikamente", ambiente)
    assert est["usados"] == ["artigo-1"] and est["historico"][0]["narracao"]


def test_without_register_does_not_consume_queue(ambiente, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(roteiros=[roteiro_dict()], revisoes=[revisao_dict()]))
    assert run(ambiente) == 0 and estado.carregar("pratikamente", ambiente)["usados"] == []


def test_sensitive_topic_requires_human(ambiente, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(roteiros=[roteiro_dict(sens="alta")], revisoes=[revisao_dict(sensivel=True)]))
    assert run(ambiente) == 3
    assert json.loads((ambiente / "out/pratikamente/artigo-1/roteiro.json").read_text(encoding="utf-8"))["exige_humano"] is True


def test_review_asks_adjust_then_ok(ambiente, monkeypatch):
    fake = FakeClaude(roteiros=[roteiro_dict()], revisoes=[revisao_dict("ajustar", correcoes=["corrigir bloco 3"]), revisao_dict()])
    monkeypatch.setattr(llm, "call_tool", fake)
    assert run(ambiente) == 0
    assert sum(1 for c in fake.chamadas if c[0] == "registrar_roteiro") == 2
    assert any("corrigir bloco 3" in c[2] for c in fake.chamadas if c[0] == "registrar_roteiro")


def test_review_keeps_asking_adjust_becomes_hold(ambiente, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(roteiros=[roteiro_dict()], revisoes=[revisao_dict("ajustar", correcoes=["x"])]))
    assert run(ambiente) == 3


def test_unresolved_validation_problems_require_human(ambiente, monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(roteiros=[roteiro_dict(palavras=6)], revisoes=[revisao_dict()]))
    assert run(ambiente) == 3


def test_empty_queue_and_short_article(ambiente, monkeypatch):
    monkeypatch.setattr(site, "listar", lambda brand, sessao=None: [])
    assert run(ambiente) == 0
    monkeypatch.setattr(site, "listar", lambda brand, sessao=None: [{"id": 1, "data": "d", "slug": "a", "link": "l", "titulo": "A"}])
    monkeypatch.setattr(site, "conteudo", lambda brand, post, sessao=None: {"titulo": "A", "link": "l", "slug": "a", "texto": "curto", "capa_url": None})
    assert run(ambiente) == 1


def test_unknown_brand(ambiente):
    assert gerar_roteiro.executar("outra", root=ambiente) == 1


def test_state_history_is_capped(tmp_path):
    est = estado.carregar("m", tmp_path)
    for i in range(80):
        estado.registrar(est, f"s{i}", {"arquetipo": "a", "gancho": "g", "ritmo": "r", "tema_visual": "t"}, "n")
    estado.salvar("m", est, tmp_path)
    assert len(estado.carregar("m", tmp_path)["historico"]) == estado.MAX_HIST
