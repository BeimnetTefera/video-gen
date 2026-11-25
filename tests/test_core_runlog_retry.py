"""Step 3: run log lines, key redaction, and retries."""

import json

import pytest

from pipeline.core import config, retry, runlog


# --- run log ---

def test_every_line_has_all_fields_in_order():
    runlog.append(module="audio", stage="narration", shot_id="S05", model="mock", seed=7)
    raw = runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()
    assert len(raw) == 1
    assert list(json.loads(raw[0])) == runlog.FIELDS


def test_one_line_per_call():
    for i in range(3):
        runlog.append(module="scenes", stage="keyframes", shot_id=f"S0{i}")
    assert [l["shot_id"] for l in runlog.read()] == ["S00", "S01", "S02"]


def test_unknown_field_rejected():
    with pytest.raises(ValueError, match="unknown"):
        runlog.append(module="x", stage="y", colour="blue")


def test_module_and_stage_required():
    with pytest.raises(ValueError):
        runlog.append(stage="y")


def test_keys_are_redacted(monkeypatch):
    secret = "AIzaFAKE-secret-key-123456"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    runlog.append(module="audio", stage="narration",
                  params={"api_key": "anything", "voice": "calm"},
                  error=f"401 for url ...?key={secret}")
    text = runlog.RUNLOG_PATH.read_text(encoding="utf-8")
    assert secret not in text
    line = runlog.read()[0]
    assert line["params"] == {"api_key": "***", "voice": "calm"}
    assert "key=***" in line["error"]


def test_keys_read_from_env_file(tmp_path, monkeypatch):
    config.ENV_PATH.write_text("CF_API_TOKEN=from-the-file-123\n", encoding="utf-8")
    assert config.get_key("CF_API_TOKEN") == "from-the-file-123"
    monkeypatch.setenv("CF_API_TOKEN", "from-environment-456")
    assert config.get_key("CF_API_TOKEN") == "from-environment-456"   # environment wins


# --- retries ---

def flaky(failures, exc=ConnectionError):
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if calls["n"] <= failures:
            raise exc("boom")
        return "done"
    return fn, calls


def test_succeeds_after_two_failures():
    fn, calls = flaky(2)
    waits, failures = [], []
    result = retry.with_retries(fn, sleep=waits.append, jitter=0,
                                on_failure=lambda a, e, w: failures.append((a, w)))
    assert result == "done" and calls["n"] == 3
    assert waits == [1.0, 2.0]                       # exponential backoff
    assert failures == [(1, 1.0), (2, 2.0)]          # every failure reported


def test_gives_up_after_three():
    fn, calls = flaky(5)
    failures = []
    with pytest.raises(ConnectionError):
        retry.with_retries(fn, sleep=lambda s: None, on_failure=lambda a, e, w: failures.append(w))
    assert calls["n"] == 3 and failures[-1] is None  # None = gave up


def test_permanent_error_is_not_retried():
    fn, calls = flaky(5, exc=retry.QuotaExceeded)
    with pytest.raises(retry.QuotaExceeded):
        retry.with_retries(fn, sleep=lambda s: None)
    assert calls["n"] == 1


# --- rate limits: honour the server's requested wait ---

class _Resp:
    def __init__(self, headers=None):
        self.headers = headers or {}


def test_server_wait_from_message_and_header():
    msg = "Rate limit exceeded (limit: 3 requests per minute on Free Tier). Please retry in 43s or upgrade."
    assert retry.server_wait(_Resp(), msg) == 43.0
    assert retry.server_wait(_Resp({"Retry-After": "12"}), "") == 12.0
    assert retry.server_wait(_Resp(), "nothing here") is None


def test_rate_limited_waits_as_long_as_asked_capped():
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if calls["n"] == 1:
            raise retry.RateLimited("429", retry_after=43)
        if calls["n"] == 2:
            raise retry.RateLimited("429", retry_after=500)   # absurd: capped
        return "ok"
    waits = []
    assert retry.with_retries(fn, sleep=waits.append, jitter=0) == "ok"
    assert waits == [44.0, retry.MAX_SERVER_WAIT_S]
