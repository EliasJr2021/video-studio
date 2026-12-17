import base64
import io
import wave

import pytest

from studio import config, doctor, tts, voz_amostras


def wav_bytes(seconds=2.0, rate=24000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return b.getvalue()


class Resp:
    def __init__(self, status=200, payload=None):
        self.status_code, self._p, self.text = status, payload or {}, str(payload)

    def json(self):
        return self._p


VOZES = ([{"name": f"pt-BR-Chirp3-HD-{n}", "ssmlGender": "FEMALE"} for n in ("Kore", "Leda", "Aoede", "Zephyr", "Achernar", "Gacrux")]
         + [{"name": f"pt-BR-Chirp3-HD-{n}", "ssmlGender": "MALE"} for n in ("Charon", "Fenrir", "Orus", "Puck", "Algenib")]
         + [{"name": "pt-BR-Neural2-A", "ssmlGender": "FEMALE"}])


def test_wav_duration():
    assert abs(tts.wav_duration(wav_bytes(2.5)) - 2.5) < 0.01


def test_choose_voices_prefers_known_and_ignores_non_chirp():
    sel = voz_amostras.escolher(VOZES, 3)
    nomes = [n for _, n in sel]
    assert nomes[:3] == ["pt-BR-Chirp3-HD-Kore", "pt-BR-Chirp3-HD-Leda", "pt-BR-Chirp3-HD-Aoede"]
    assert "pt-BR-Neural2-A" not in nomes and len(sel) == 6


def test_synthesize_builds_request_and_decodes(monkeypatch):
    seen = {}

    def fake(method, url, **k):
        seen.update(method=method, url=url, json=k.get("json"))
        return Resp(200, {"audioContent": base64.b64encode(wav_bytes(1.0)).decode()})
    monkeypatch.setattr(tts.requests, "request", fake)
    out = tts.synthesize("olá", "pt-BR-Chirp3-HD-Kore", "tok", rate=1.1)
    assert tts.wav_duration(out) == pytest.approx(1.0, abs=0.01)
    body = seen["json"]
    assert body["voice"] == {"languageCode": "pt-BR", "name": "pt-BR-Chirp3-HD-Kore"}
    assert body["audioConfig"]["speakingRate"] == 1.1 and seen["url"].endswith("text:synthesize")


def test_http_error_raises(monkeypatch):
    monkeypatch.setattr(tts.requests, "request", lambda *a, **k: Resp(403, {"error": "x"}))
    with pytest.raises(tts.TTSError):
        tts.synthesize("a", "v", "tok")


def test_samples_main_writes_files_and_summary(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(voz_amostras, "OUT", tmp_path / "amostras")
    monkeypatch.setattr(tts, "token", lambda: "tok")
    monkeypatch.setattr(tts, "list_voices", lambda tok, language="pt-BR": VOZES)
    monkeypatch.setattr(tts, "synthesize", lambda text, voice, tok, rate=1.0, language="pt-BR": wav_bytes(20.0))
    monkeypatch.setenv("VOZES_POR_GENERO", "2")
    assert voz_amostras.main() == 0
    files = sorted(p.name for p in (tmp_path / "amostras").glob("*.wav"))
    assert len(files) == 8 and "historia_F_Kore.wav" in files and "pratikamente_M_Charon.wav" in files
    resumo = (tmp_path / "amostras" / "resumo.md").read_text(encoding="utf-8")
    assert "Palavras/s" in resumo and "pt-BR-Chirp3-HD-Charon" in resumo


def test_samples_fail_without_credentials(monkeypatch, capsys):
    monkeypatch.delenv("GOOGLE_TTS_CREDENTIALS_JSON", raising=False)
    assert voz_amostras.main() == 1
    assert "ausente" in capsys.readouterr().out


def test_doctor_validates_chosen_voice(monkeypatch):
    brand = config.load_brands()["historia"]
    brand.voz.nome = "pt-BR-Chirp3-HD-Charon"
    monkeypatch.setattr(doctor, "_VOZES", {"pt-BR-Chirp3-HD-Charon"})
    assert doctor.check_voz_escolhida(brand).status == doctor.OK
    brand.voz.nome = "pt-BR-Chirp3-HD-Inexistente"
    assert doctor.check_voz_escolhida(brand).status == doctor.FALHA
    monkeypatch.setattr(doctor, "_VOZES", None)
    assert doctor.check_voz_escolhida(brand).status == doctor.PENDENTE
    brand.voz.nome = ""
    assert doctor.check_voz_escolhida(brand) is None
