import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from studio import ativos, biblioteca, sintese

ROOT = Path(__file__).resolve().parent.parent
com_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg ausente")


def test_license_policy():
    ok = ["CC0", "Public domain", "PD-old-100", "Public Domain Mark", "CC0 1.0"]
    ruim = ["CC BY 4.0", "CC BY-SA 3.0", "GFDL", "", "Fair use", "CC BY-NC 4.0"]
    assert all(ativos.licenca_permitida(x) for x in ok)
    assert not any(ativos.licenca_permitida(x) for x in ruim)


def test_manifest_is_wellformed():
    faixas = yaml.safe_load((ROOT / "assets/music/manifest.yaml").read_text(encoding="utf-8"))["faixas"]
    ids = [f["id"] for f in faixas]
    assert len(ids) == len(set(ids)) >= 8
    for f in faixas:
        assert f["titulo"].endswith((".ogg", ".flac", ".mp3", ".wav")) and f["obra"] and f["humor"]
        assert set(f["humor"]) <= {"calmo", "misterio", "dramatico", "epico"}


class Resp:
    def __init__(self, payload=None, content=b"", status=200):
        self._p, self._c, self.status_code = payload or {}, content, status

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def iter_content(self, n):
        yield self._c

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def info_payload(licenca="CC0", titulo="Faixa.ogg", url="https://upload.example/Faixa.wav"):
    return {"query": {"pages": {"1": {"title": "File:" + titulo, "imageinfo": [{
        "url": url, "mime": "audio/ogg", "size": 1000,
        "extmetadata": {"LicenseShortName": {"value": licenca}, "Artist": {"value": "<a>Musopen</a>"}}}]}}}}


class FakeSession:
    def __init__(self, licenca="CC0", wav=b"", missing=False):
        self.licenca, self.wav, self.missing = licenca, wav, missing
        self.headers = {}

    def get(self, url, params=None, **k):
        if "api.php" in url:
            if self.missing and params.get("prop"):
                return Resp({"query": {"pages": {"-1": {"missing": ""}}}})
            if params.get("list") == "search":
                return Resp({"query": {"search": []}})
            return Resp(info_payload(self.licenca))
        return Resp(content=self.wav)


@pytest.fixture
def wav_bytes(tmp_path):
    p = tmp_path / "x.wav"
    sintese.salvar_wav(p, sintese.camada("claro", dur=40.0))
    return p.read_bytes()


ITEM = {"id": "teste", "titulo": "Faixa.ogg", "obra": "Autor, Obra", "humor": ["calmo"]}


@com_ffmpeg
def test_process_track_ok(tmp_path, wav_bytes):
    ent, msg = ativos.processar_faixa(FakeSession(wav=wav_bytes), ITEM, tmp_path, tmp_path / "dl")
    assert msg == "ok" and ent["tipo"] == "musica" and ent["licenca"] == "CC0"
    assert (tmp_path / ent["arquivo"]).exists() and ent["duracao_s"] > 35 and len(ent["sha256"]) == 64
    assert "Musopen" in ent["credito"] and ent["fonte"].startswith("https://commons.wikimedia.org/wiki/File:")


@com_ffmpeg
def test_process_track_rejects_bad_license_and_missing(tmp_path, wav_bytes):
    ent, msg = ativos.processar_faixa(FakeSession(licenca="CC BY-SA 4.0", wav=wav_bytes), ITEM, tmp_path, tmp_path / "dl")
    assert ent is None and "licença" in msg and not (tmp_path / "assets/music/teste.mp3").exists()
    ent, msg = ativos.processar_faixa(FakeSession(missing=True), ITEM, tmp_path, tmp_path / "dl")
    assert ent is None and "não encontrado" in msg


@com_ffmpeg
def test_process_track_rejects_too_short(tmp_path):
    p = tmp_path / "curto.wav"
    sintese.salvar_wav(p, sintese.camada("claro", dur=8.0))
    ent, msg = ativos.processar_faixa(FakeSession(wav=p.read_bytes()), ITEM, tmp_path, tmp_path / "dl")
    assert ent is None and "curta" in msg


@com_ffmpeg
def test_full_run_is_idempotent_and_writes_ledger(tmp_path, monkeypatch, wav_bytes):
    (tmp_path / "assets/music").mkdir(parents=True)
    shutil.copy(ROOT / "assets/LICENSES.md", tmp_path / "assets/LICENSES.md")
    manifest = {"faixas": [dict(ITEM, id=f"t{i}", titulo=f"F{i}.ogg") for i in range(2)]}
    (tmp_path / "assets/music/manifest.yaml").write_text(yaml.dump(manifest), encoding="utf-8")
    monkeypatch.setattr(ativos.requests, "Session", lambda: FakeSession(wav=wav_bytes))
    monkeypatch.setattr(ativos.time, "sleep", lambda s: None)
    monkeypatch.setenv("MIN_MUSICAS", "2")
    assert ativos.main(tmp_path) == 0
    lib = json.loads((tmp_path / "assets/library.json").read_text(encoding="utf-8"))["itens"]
    tipos = [e["tipo"] for e in lib]
    assert tipos.count("musica") == 2 and tipos.count("sfx") == len(sintese.EFEITOS) and tipos.count("camada") == 2
    lic = (tmp_path / "assets/LICENSES.md").read_text(encoding="utf-8")
    assert "Fonte Anton" in lic or "Anton" in lic                    # tabela de fontes preservada
    assert lic.count(ativos.MARCA_INI) == 1 and "Musopen" in lic and ativos.LIC_SINTESE in lic
    primeira = (tmp_path / "assets/library.json").read_text(encoding="utf-8")
    assert ativos.main(tmp_path) == 0                                # segunda execução não duplica
    assert (tmp_path / "assets/library.json").read_text(encoding="utf-8") == primeira
    assert (tmp_path / "assets/LICENSES.md").read_text(encoding="utf-8").count(ativos.MARCA_INI) == 1


@com_ffmpeg
def test_run_fails_when_too_few_tracks(tmp_path, monkeypatch):
    (tmp_path / "assets/music").mkdir(parents=True)
    (tmp_path / "assets/music/manifest.yaml").write_text(yaml.dump({"faixas": [ITEM]}), encoding="utf-8")
    monkeypatch.setattr(ativos.requests, "Session", lambda: FakeSession(licenca="CC BY 4.0"))
    monkeypatch.setattr(ativos.time, "sleep", lambda s: None)
    monkeypatch.setenv("MIN_MUSICAS", "6")
    assert ativos.main(tmp_path) == 1


def test_library_selection(tmp_path):
    itens = {f"m{i}": {"id": f"m{i}", "tipo": "musica", "arquivo": "x", "humor": ["calmo"] if i < 3 else ["epico"],
                       "duracao_s": 300, "licenca": "CC0", "fonte": "f", "autor": "a", "credito": f"Obra {i} (Musopen)",
                       "sha256": "0" * 64, "origem": "commons"} for i in range(5)}
    itens["s1"] = {**itens["m0"], "id": "s1", "tipo": "sfx", "humor": ["calmo"]}
    ativos.salvar_biblioteca(itens, tmp_path)
    a = biblioteca.escolher_musica("calmo", "video-1", root=tmp_path)
    assert a["id"] in {"m0", "m1", "m2"} and a == biblioteca.escolher_musica("calmo", "video-1", root=tmp_path)
    b = biblioteca.escolher_musica("calmo", "video-1", recentes=(a["id"],), root=tmp_path)
    assert b["id"] != a["id"]
    assert biblioteca.escolher_musica("misterio", "x", root=tmp_path)["tipo"] == "musica"     # humor sem faixa: cai para qualquer
    assert biblioteca.efeito("s1", tmp_path)["tipo"] == "sfx" and biblioteca.efeito("nada", tmp_path) is None
    assert biblioteca.creditos([itens["m0"], itens["m1"], itens["s1"]]) == "Música: Obra 0 (Musopen)\nMúsica: Obra 1 (Musopen)"


def test_fails_fast_without_ffmpeg(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ativos.shutil, "which", lambda b: None)
    assert ativos.main(tmp_path) == 2
    assert "ffmpeg" in capsys.readouterr().out and not (tmp_path / "assets").exists()


def test_manifest_has_no_cc_by_sa_track():
    ids = [f["id"] for f in yaml.safe_load((ROOT / "assets/music/manifest.yaml").read_text(encoding="utf-8"))["faixas"]]
    assert "pachelbel_canon" not in ids        # CC BY-SA 3.0: recusada pela política de licenças


def test_workflows_install_ffmpeg():
    for nome in ("ativos.yml", "doctor.yml"):
        assert "apt-get install -y ffmpeg" in (ROOT / ".github/workflows" / nome).read_text(encoding="utf-8")
