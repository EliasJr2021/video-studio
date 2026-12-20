import pytest

from studio import antiplagio, config, llm, revisao, roteiro as rot, variedade
from tests.fakes import FakeClaude, artigo_texto, revisao_dict, roteiro_dict

STUDIO = config.load_studio()
BRAND = config.load_brands()["pratikamente"]
ARTIGO = {"titulo": "Um artigo", "link": "https://x/y/", "slug": "y", "texto": artigo_texto()}
FORMULA = {"arquetipo": "misterio", "gancho": "pergunta", "ritmo": "medio", "tema_visual": "gravura"}


def modelo(**kw):
    return rot.Roteiro.model_validate(roteiro_dict(**kw))


def test_targets_follow_voice_speed():
    BRAND.voz.palavras_por_s = 2.5
    m = rot.metas(BRAND, STUDIO)
    assert m["palavras_alvo"] == 172 and (m["palavras_min"], m["palavras_max"]) == (155, 189)
    BRAND.voz.palavras_por_s = 2.2
    try:
        assert rot.metas(BRAND, STUDIO)["palavras_alvo"] == 152
    finally:
        BRAND.voz.palavras_por_s = 2.4


def test_valid_script_has_no_problems():
    assert rot.validar(modelo(), BRAND, STUDIO, ARTIGO["texto"], []) == []


def test_validation_catches_each_rule():
    v = lambda r, h=None, art=ARTIGO["texto"]: rot.validar(r, BRAND, STUDIO, art, h or [])  # noqa: E731
    assert any("palavras" in p for p in v(modelo(palavras=6)))
    assert any("blocos" in p for p in v(modelo(n=9, palavras=18)))
    d = roteiro_dict(); d["blocos"][3]["narracao"] += " hoje ninguém sabe"
    assert any("proibida" in p for p in v(rot.Roteiro.model_validate(d)))
    d = roteiro_dict(); d["blocos"][0]["funcao"] = "corpo"
    assert any("gancho" in p for p in v(rot.Roteiro.model_validate(d)))
    d = roteiro_dict(); d["citacoes"] = [{"texto": " ".join(["palavra"] * 16), "fonte": "x"}]
    assert any("citação" in p for p in v(rot.Roteiro.model_validate(d)))


def test_validation_antiplagiarism_and_similarity():
    r = modelo()
    copiado = r.narracao                                    # o próprio roteiro vira o "artigo"
    assert any("repete" in p for p in rot.validar(r, BRAND, STUDIO, copiado, []))
    hist = [{"slug": "anterior", "narracao": r.narracao}]
    assert any("parecido" in p for p in rot.validar(r, BRAND, STUDIO, ARTIGO["texto"], hist))


def test_antiplagio_numbers():
    a = "um dois três quatro cinco seis sete oito nove dez onze doze"
    assert antiplagio.sobreposicao(a, a) == 1.0 and antiplagio.sobreposicao("alfa beta " * 20, a) == 0.0
    assert antiplagio.trechos_copiados(a, a)[0].startswith("um dois")


def test_variety_is_deterministic_and_avoids_recent():
    hist = [{"arquetipo": a, "gancho": "pergunta", "ritmo": "medio", "tema_visual": "noir"} for a in sorted(variedade.ARQUETIPOS)[:6]]
    f1 = variedade.escolher(hist, "s1")
    assert f1 == variedade.escolher(hist, "s1")
    assert f1["arquetipo"] not in {h["arquetipo"] for h in hist} and f1["gancho"] != "pergunta" and f1["tema_visual"] != "noir"
    assert variedade.similaridade("a b c d e f", "a b c d e f") == 1.0 and variedade.similaridade("a b c d", "x y z w") == 0.0


def test_generate_retries_with_feedback(monkeypatch):
    fake = FakeClaude(roteiros=[roteiro_dict(palavras=6), roteiro_dict()])
    monkeypatch.setattr(llm, "call_tool", fake)
    r, pend = rot.gerar(BRAND, STUDIO, ARTIGO, FORMULA, [])
    assert pend == [] and r.palavras == 165 and len(fake.chamadas) == 2
    assert "CORREÇÕES OBRIGATÓRIAS" in fake.chamadas[1][2] and "palavras" in fake.chamadas[1][2]
    assert "Parágrafo 1" in fake.chamadas[0][2] and "misterio" in fake.chamadas[0][2]      # artigo e fórmula no pedido
    assert "Pratikamente" in fake.chamadas[0][1]                                              # marca no sistema


def test_generate_gives_pending_after_attempts(monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(roteiros=[roteiro_dict(palavras=6)]))
    r, pend = rot.gerar(BRAND, STUDIO, ARTIGO, FORMULA, [], tentativas=2)
    assert pend and r.palavras < 155


def test_generate_survives_invalid_format(monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(roteiros=[{"serie": "x"}, roteiro_dict()]))
    r, pend = rot.gerar(BRAND, STUDIO, ARTIGO, FORMULA, [])
    assert pend == [] and r.palavras == 165


def test_review_rules(monkeypatch):
    monkeypatch.setattr(llm, "call_tool", FakeClaude(revisoes=[revisao_dict()]))
    r = modelo()
    rev = revisao.revisar(r, ARTIGO, STUDIO)
    assert rev.veredito == "ok" and not revisao.exige_humano(rev, r)
    assert revisao.exige_humano(revisao.Revisao(veredito="reter"), r)
    assert revisao.exige_humano(revisao.Revisao(veredito="ok", tema_sensivel=True), r)
    assert revisao.exige_humano(rev, modelo(sens="alta"))
    monkeypatch.setattr(llm, "call_tool", FakeClaude(revisoes=[revisao_dict(sensivel=True)]))
    assert "revisão humana obrigatória" in revisao.revisar(r, ARTIGO, STUDIO).motivos[-1]


def test_prompts_have_no_unfilled_placeholders():
    sis, usr = rot._prompts(BRAND, STUDIO, FORMULA, ARTIGO, ["algo"])
    assert "[[" not in sis and "[[" not in usr
