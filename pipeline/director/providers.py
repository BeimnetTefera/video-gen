"""Director providers: mock (no key, returns the storyboard unchanged) and real (Gemini).

The real provider talks to the Gemini REST API directly with requests, so there
is no SDK dependency. Model id, endpoint and temperature come from
storyboard.json (providers.director), never from code.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import requests

from pipeline.core import config, retry, runlog
from pipeline.core.providers import register

TIMEOUT_S = 120

# Indirection so tests can replace the network.
http = requests.post


@dataclass
class Reply:
    storyboard: dict
    summary: str
    questions: list[str] = field(default_factory=list)
    raw: str = ""


@dataclass
class Conversation:
    """Messages sent so far, so a repair request keeps the context."""
    system: str
    turns: list[tuple[str, str]] = field(default_factory=list)   # (role, text)


@register("director", "mock")
class MockDirector:
    mode = "mock"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def ask(self, convo: Conversation, board: dict, stage: str) -> str:
        t0 = time.perf_counter()
        reply = json.dumps({"storyboard": board,
                            "summary": "Mock mode: storyboard returned unchanged. "
                                       "Add a GEMINI_API_KEY and set providers.director.mode to real.",
                            "questions": []})
        runlog.append(module="director", stage=stage, model="mock", params=self.cfg["params"],
                      latency_s=time.perf_counter() - t0)
        return reply


@register("director", "real")
class GeminiDirector:
    mode = "real"

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.key = config.get_key("GEMINI_API_KEY")

    def _url(self) -> str:
        return f"{self.cfg['endpoint'].rstrip('/')}/models/{self.cfg['model']}:generateContent"

    def _body(self, convo: Conversation) -> dict:
        return {
            "systemInstruction": {"parts": [{"text": convo.system}]},
            "contents": [{"role": role, "parts": [{"text": text}]} for role, text in convo.turns],
            "generationConfig": {
                "temperature": self.cfg["params"].get("temperature", 0.4),
                "responseMimeType": "application/json",
            },
        }

    def _call(self, convo: Conversation) -> str:
        resp = http(self._url(), json=self._body(convo), timeout=TIMEOUT_S,
                    headers={"x-goog-api-key": self.key, "Content-Type": "application/json"})
        if resp.status_code == 429:
            msg = _error_text(resp)
            if any(w in msg.lower() for w in ("per day", "quota exceeded for requests per day")):
                raise retry.QuotaExceeded(f"Gemini daily quota: {msg}")
            raise retry.RateLimited(f"Gemini HTTP 429: {msg}", retry.server_wait(resp, msg))
        if resp.status_code in (400, 401, 403, 404):
            raise retry.PermanentError(f"Gemini HTTP {resp.status_code}: {_error_text(resp)}")
        if resp.status_code != 200:
            raise RuntimeError(f"Gemini HTTP {resp.status_code}: {_error_text(resp)}")
        data = resp.json()
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError):
            reason = data.get("promptFeedback") or data.get("candidates", [{}])[0].get("finishReason")
            raise retry.PermanentError(f"Gemini returned no text ({reason})")

    def ask(self, convo: Conversation, board: dict, stage: str) -> str:
        log = dict(module="director", stage=stage, model=self.cfg["model"], params=self.cfg["params"])

        def failed(attempt, err, wait):
            runlog.append(**log, status="retry" if wait else "error",
                          error=f"attempt {attempt}: {type(err).__name__}: {err}")

        t0 = time.perf_counter()
        text = retry.with_retries(lambda: self._call(convo), on_failure=failed)
        runlog.append(**log, latency_s=time.perf_counter() - t0)
        return text


def _error_text(resp) -> str:
    try:
        return resp.json().get("error", {}).get("message", "")[:200]
    except ValueError:
        return resp.text[:200]
