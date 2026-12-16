import json

import pytest

from studio import config, doctor


class Resp:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code, self._p, self.headers = status, payload or {}, headers or {}

    def json(self):
        return self._p


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in config.SEGREDOS:
        monkeypatch.delenv(k, raising=False)


def test_no_secrets_is_pending_not_failure(monkeypatch):
    monkeypatch.setattr(doctor.requests, "get", lambda *a, **k: Resp(200, {}, {"X-WP-Total": "141"}))
    checks = doctor.run()
    by = {c.nome: c for c in checks}
    assert by["Anthropic (Claude)"].status == doctor.PENDENTE
    assert by["Google Text-to-Speech"].status == doctor.PENDENTE
    assert by["site pratikamente"].status == doctor.OK and "141" in by["site pratikamente"].detalhe
    assert not [c for c in checks if c.status == doctor.FALHA]
    assert doctor.main([]) == 0
    assert doctor.main(["--strict"]) == 1          # estrito: Anthropic e TTS são obrigatórios


def test_invalid_present_secret_fails(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(doctor.requests, "get", lambda url, **k: Resp(401 if "anthropic" in url else 200, {}, {"X-WP-Total": "1"}))
    assert doctor.check_anthropic().status == doctor.FALHA
    assert doctor.main([]) == 1


def test_valid_keys(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")

    def fake_get(url, **k):
        if "anthropic" in url:
            return Resp(200, {"data": []})
        if "generativelanguage" in url:
            return Resp(200, {"models": [{"name": "models/gemini-nano-banana-2.1"}]})
        if "cloudflare" in url:
            return Resp(200, {"result": {"status": "active"}})
        return Resp(200, {}, {"X-WP-Total": "5"})
    monkeypatch.setattr(doctor.requests, "get", fake_get)
    assert doctor.check_anthropic().status == doctor.OK
    g = doctor.check_gemini(config.load_studio())
    assert g.status == doctor.OK and "disponível" in g.detalhe
    assert doctor.check_cloudflare().status == doctor.OK


def test_gemini_model_missing_is_warning_text(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setattr(doctor.requests, "get", lambda *a, **k: Resp(200, {"models": [{"name": "models/outro"}]}))
    c = doctor.check_gemini(config.load_studio())
    assert c.status == doctor.OK and "não apareceu" in c.detalhe


def test_tts_bad_json_fails_and_never_prints_secret(monkeypatch, capsys):
    monkeypatch.setenv("GOOGLE_TTS_CREDENTIALS_JSON", "isto-nao-e-json-SEGREDO123")
    monkeypatch.setattr(doctor.requests, "get", lambda *a, **k: Resp(200, {}, {"X-WP-Total": "1"}))
    c = doctor.check_google_tts()
    assert c.status == doctor.FALHA and "SEGREDO123" not in c.detalhe
    doctor.main([])
    assert "SEGREDO123" not in capsys.readouterr().out


def test_site_down(monkeypatch):
    monkeypatch.setattr(doctor.requests, "get", lambda *a, **k: Resp(403))
    assert doctor.check_site(config.load_brands()["historia"]).status == doctor.FALHA


def test_workflow_has_no_secrets_in_run_lines():
    import yaml
    from pathlib import Path
    wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/doctor.yml").read_text())
    job = wf["jobs"]["doctor"]
    assert wf["permissions"] == {"contents": "read"}
    for step in job["steps"]:
        assert "secrets." not in step.get("run", "")
