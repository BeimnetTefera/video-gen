"""Text-to-speech providers.

mock: silence of the estimated length (words / words_per_second), as a real WAV.
real: Gemini TTS through the Interactions API (POST {endpoint}/interactions),
      which returns a complete WAV (24 kHz, mono, 16-bit PCM) as base64.

Voice, style, model and endpoint come from storyboard.json (providers.narration).
"""

from __future__ import annotations

import base64
import json
import io
import wave
from pathlib import Path

import requests

from pipeline.core import config, retry, runlog
from pipeline.core.providers import register

SAMPLE_RATE = 24000
TIMEOUT_S = 120

http = requests.post  # indirection so tests can fake the network


def wav_duration(path_or_bytes) -> float:
    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else open(path_or_bytes, "rb")
    with src, wave.open(src) as w:
        return w.getnframes() / float(w.getframerate())


def write_silence(path: Path, seconds: float) -> None:
    frames = int(round(seconds * SAMPLE_RATE))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(b"\x00\x00" * frames)


def estimate_seconds(text: str, words_per_second: float) -> float:
    return round(max(0.6, len(text.split()) / words_per_second), 2)


@register("narration", "mock")
class MockTTS:
    mode = "mock"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def synthesize(self, text: str, out: Path, log: dict | None = None, model: str | None = None) -> dict:
        wps = float(self.cfg["params"].get("mock_words_per_second", 2.3))
        write_silence(out, estimate_seconds(text, wps))
        return {}


@register("narration", "real")
class GeminiTTS:
    mode = "real"

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.key = config.get_key("GEMINI_API_KEY")

    def body(self, text: str, model: str | None = None, inline_style: bool = False) -> dict:
        """The style goes in a speech annotation; older models that refuse annotations get it as
        a spoken-direction prefix instead ("Read this ...: <text>"), which they don't voice."""
        p = self.cfg["params"]
        content = {"type": "text", "text": text}
        if p.get("style") and inline_style:
            content["text"] = f"Read the following in this manner. {p['style']}\nText: {text}"
        elif p.get("style"):
            content["annotations"] = [{"type": "speech_metadata", "style": p["style"]}]
        body = {
            "model": model or self.cfg["model"],
            "input": [{"type": "user_input", "content": [content]}],
            "response_format": {"type": "audio"},
        }
        if p.get("voice"):
            body["generation_config"] = {"speech_config": [{"voice": p["voice"]}]}
        return body

    def _call(self, text: str, model: str | None = None) -> bytes:
        url = self.cfg["endpoint"].rstrip("/") + "/interactions"
        resp = http(url, json=self.body(text, model), timeout=TIMEOUT_S,
                    headers={"x-goog-api-key": self.key, "Content-Type": "application/json"})
        msg = _error_text(resp)
        if resp.status_code == 400 and "not supported" in msg.lower() and self.cfg["params"].get("style"):
            resp = http(url, json=self.body(text, model, inline_style=True), timeout=TIMEOUT_S,
                        headers={"x-goog-api-key": self.key, "Content-Type": "application/json"})
            msg = _error_text(resp)
        if resp.status_code == 429 and any(w in msg.lower() for w in ("quota", "per day", "exhausted")):
            raise retry.QuotaExceeded(f"Gemini TTS quota: {msg}")
        if resp.status_code == 429:
            raise retry.RateLimited(f"Gemini TTS HTTP 429: {msg}", retry.server_wait(resp, msg))
        if resp.status_code in (400, 401, 403, 404):
            raise retry.PermanentError(f"Gemini TTS HTTP {resp.status_code}: {msg}")
        if resp.status_code != 200:
            raise RuntimeError(f"Gemini TTS HTTP {resp.status_code}: {msg}")
        audio = extract_audio(resp.json())
        if audio is None:
            raise retry.PermanentError("Gemini TTS reply had no audio block")
        if audio[:4] != b"RIFF":          # older models reply with raw 16-bit mono PCM at 24 kHz
            import io
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(24000)
                w.writeframes(audio)
            audio = buf.getvalue()
        return audio

    def synthesize(self, text: str, out: Path, log: dict | None = None, model: str | None = None) -> dict:
        def failed(attempt, err, wait):
            if log:
                runlog.append(**log, status="retry" if wait else "error",
                              error=f"attempt {attempt}: {type(err).__name__}: {err}")
        out.write_bytes(retry.with_retries(lambda: self._call(text, model), on_failure=failed))
        return {}


def extract_audio(data: dict) -> bytes | None:
    """The last audio block in steps[].content[] (as documented for raw REST replies)."""
    found = None
    for step in data.get("steps") or []:
        if step.get("type") != "model_output":
            continue
        for item in step.get("content") or []:
            if item.get("type") == "audio" and item.get("data"):
                found = item["data"]
    return base64.b64decode(found) if found else None


# ---------- Addis AI (Amharic, Afaan Oromo, Tigrinya) ----------

ADDIS_DEFAULTS = {
    "endpoint": "https://api.addisassistant.com/api/v1/voice/generations",
    "model": "addis-voices-2",
    "voices": {"am": "am-hamen", "om": "om-bikila", "ti": "ti-berhane"},
    "output_format": "wav_44100",
}
ADDIS_LANGUAGES = set(ADDIS_DEFAULTS["voices"])
http_get = requests.get  # indirection so tests can fake the download


def addis_settings(cfg: dict, language: str) -> dict:
    """providers.narration.params.addis overrides the defaults (docs checked 2026-11-25)."""
    s = {**ADDIS_DEFAULTS, **(cfg["params"].get("addis") or {})}
    voices = {**ADDIS_DEFAULTS["voices"], **(s.get("voices") or {})}
    return {"endpoint": s["endpoint"], "model": s["model"], "voice_id": voices.get(language),
            "output_format": s["output_format"], "speed": s.get("speed")}


class AddisTTS:
    """POST {text, voice_id, language, output_format} with header x-api-key; the reply's
    data.audio_url is a signed link to the clip, downloaded right away. Anything that
    isn't already a WAV is converted with FFmpeg so the rest of the pipeline sees WAV."""
    mode = "real"

    def __init__(self, cfg: dict, language: str):
        self.cfg, self.language = cfg, language
        self.key = config.get_key("ADDIS_API_KEY")
        self.s = addis_settings(cfg, language)

    def body(self, text: str) -> dict:
        import hashlib
        b = {"text": text, "voice_id": self.s["voice_id"], "language": self.language,
             "output_format": self.s["output_format"]}
        if self.s.get("speed"):
            b["speed"] = self.s["speed"]
        # Same request, same id: a retry after a timeout isn't billed twice. The id covers EVERY
        # field, or Addis replays an old clip when only a setting (e.g. speed) changed (F-26).
        b["client_request_id"] = hashlib.sha256(json.dumps(b, sort_keys=True, ensure_ascii=False)
                                                .encode()).hexdigest()[:32]
        return b

    def _call(self, text: str) -> bytes:
        resp = http(self.s["endpoint"], json=self.body(text), timeout=TIMEOUT_S,
                    headers={"x-api-key": self.key or "", "Content-Type": "application/json"})
        msg = _addis_error(resp)
        if resp.status_code == 402:
            raise retry.QuotaExceeded(f"Addis AI balance used up (HTTP 402): {msg}. Top up at addisassistant.com")
        if resp.status_code == 429:
            raise retry.RateLimited(f"Addis AI HTTP 429: {msg}", retry.server_wait(resp, msg))
        if resp.status_code in (400, 401, 403, 404, 422):
            raise retry.PermanentError(f"Addis AI HTTP {resp.status_code}: {msg}")
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"Addis AI HTTP {resp.status_code}: {msg}")
        data = resp.json().get("data") or {}
        url = data.get("audio_url")
        if not url:
            raise retry.PermanentError(f"Addis AI reply had no audio_url (keys: {sorted(data)})")
        audio = http_get(url, timeout=TIMEOUT_S)
        if audio.status_code != 200:
            raise RuntimeError(f"Addis AI audio download HTTP {audio.status_code}")
        return audio.content

    def synthesize(self, text: str, out: Path, log: dict | None = None, model: str | None = None) -> dict:
        def failed(attempt, err, wait):
            if log:
                runlog.append(**log, status="retry" if wait else "error",
                              error=f"attempt {attempt}: {type(err).__name__}: {err}")
        raw = retry.with_retries(lambda: self._call(text), on_failure=failed)
        if raw[:4] == b"RIFF":
            out.write_bytes(raw)
        else:   # mp3 or anything else: convert, so durations and mixing work the same
            from pipeline.core import ffmpeg
            src = out.with_name(out.stem + ".src")
            src.write_bytes(raw)
            try:
                ffmpeg.run(["-y", "-i", src, "-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le", "-f", "wav", out],
                           "Addis AI audio to WAV")
            finally:
                src.unlink(missing_ok=True)
        return {}


_VOICE_CACHE: dict[str, tuple[float, list[dict]]] = {}


def addis_voices(language: str, ttl_s: int = 3600) -> list[dict]:
    """The Addis AI voice catalogue for a language (id, name, gender, style, tags), cached for an hour.
    Previews are free: GET /voices/{id}/preview returns a CDN link."""
    import time as _t
    hit = _VOICE_CACHE.get(language)
    if hit and _t.time() - hit[0] < ttl_s:
        return hit[1]
    key = config.get_key("ADDIS_API_KEY")
    if not key:
        raise retry.PermanentError("ADDIS_API_KEY is missing (Setup > Amharic narration).")
    base = ADDIS_DEFAULTS["endpoint"].rsplit("/generations", 1)[0]
    resp = http_get(f"{base}/voices?language={language}", headers={"x-api-key": key}, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"Addis AI voices HTTP {resp.status_code}: {_addis_error(resp)}")
    data = resp.json().get("data") or []
    voices = [{k: v.get(k) for k in ("id", "name", "gender", "style", "tags")} for v in data if v.get("id")]
    _VOICE_CACHE[language] = (_t.time(), voices)
    return voices


def addis_preview_url(voice_id: str) -> str | None:
    key = config.get_key("ADDIS_API_KEY")
    base = ADDIS_DEFAULTS["endpoint"].rsplit("/generations", 1)[0]
    resp = http_get(f"{base}/voices/{voice_id}/preview", headers={"x-api-key": key or ""}, timeout=30)
    return (resp.json().get("data") or {}).get("audio_url") if resp.status_code == 200 else None


# ---------- pace (any engine) ----------

TEMPO_RANGE = (0.75, 1.25)


def apply_tempo(path: Path, tempo: float) -> None:
    """Slow down or speed up a voice line without changing its pitch (FFmpeg atempo), in place.
    Addis AI's own `speed` setting made no measurable difference (F-26), so pace is set here."""
    if not tempo or abs(tempo - 1.0) < 1e-3:
        return
    lo, hi = TEMPO_RANGE
    tempo = min(max(float(tempo), lo), hi)
    from pipeline.core import ffmpeg
    src = path.with_name(path.stem + ".pretempo.wav")
    path.replace(src)
    try:
        ffmpeg.run(["-y", "-i", src, "-af", f"atempo={tempo:.3f}", "-c:a", "pcm_s16le", "-f", "wav", path],
                   f"pace {tempo:.2f}")
    finally:
        src.unlink(missing_ok=True)


def _addis_error(resp) -> str:
    try:
        body = resp.json()
    except ValueError:
        return (getattr(resp, "text", "") or "")[:200]
    err = body.get("error") or body.get("message") or ""
    if isinstance(err, dict):
        err = err.get("message", "")
    return str(err)[:200]


def _error_text(resp) -> str:
    try:
        return str(resp.json().get("error", {}).get("message", ""))[:200]
    except ValueError:
        return (getattr(resp, "text", "") or "")[:200]
