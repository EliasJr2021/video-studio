"""Google Cloud Text-to-Speech (REST) com a conta de serviço do segredo GOOGLE_TTS_CREDENTIALS_JSON."""
import base64
import io
import json
import time
import wave

import requests

from . import config

BASE = "https://texttospeech.googleapis.com/v1"


class TTSError(RuntimeError):
    pass


def token() -> str:
    raw = config.secret("GOOGLE_TTS_CREDENTIALS_JSON")
    if not raw:
        raise TTSError("segredo GOOGLE_TTS_CREDENTIALS_JSON ausente")
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    try:
        creds = service_account.Credentials.from_service_account_info(
            json.loads(raw), scopes=["https://www.googleapis.com/auth/cloud-platform"])
        creds.refresh(Request())
    except Exception as e:  # noqa: BLE001
        raise TTSError(f"credencial inválida: {type(e).__name__}") from e
    return creds.token


def _call(method: str, path: str, tok: str, **kw) -> dict:
    last = ""
    for attempt in range(3):
        r = requests.request(method, f"{BASE}/{path}", headers={"Authorization": f"Bearer {tok}"}, timeout=90, **kw)
        if r.status_code in (429, 500, 502, 503, 504):
            last = f"HTTP {r.status_code}"
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise TTSError(f"HTTP {r.status_code}: {r.text[:200]}")
        return r.json()
    raise TTSError(last or "falha")


def list_voices(tok: str, language: str = "pt-BR") -> list[dict]:
    return _call("GET", "voices", tok, params={"languageCode": language}).get("voices", [])


def synthesize(text: str, voice: str, tok: str, rate: float = 1.0, language: str = "pt-BR") -> bytes:
    """Devolve um arquivo WAV (LINEAR16, 24 kHz, mono)."""
    body = {"input": {"text": text},
            "voice": {"languageCode": language, "name": voice},
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000, "speakingRate": rate}}
    data = _call("POST", "text:synthesize", tok, json=body)
    audio = data.get("audioContent")
    if not audio:
        raise TTSError("resposta sem áudio")
    return base64.b64decode(audio)


def wav_duration(wav_bytes: bytes) -> float:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        return w.getnframes() / float(w.getframerate())
