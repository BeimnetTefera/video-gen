"""Step 3b: bring your own key. The network is faked; no real keys or calls."""

import copy
import json

import pytest

from pipeline.cli import main
from pipeline.core import catalog, config, providers, runlog, setup
from pipeline.core import storyboard as sb

FAKE_KEY = "AIzaFAKE-0123456789-secret"


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body or {}

    def json(self):
        return self._body


@pytest.fixture
def net(monkeypatch):
    """Fake network: answers by host, records every call."""
    calls, answers = [], {}

    def fake(method, url, **kw):
        calls.append({"method": method, "url": url, **kw})
        for host, resp in answers.items():
            if host in url:
                return resp
        return FakeResponse(200)
    monkeypatch.setattr(catalog, "http", fake)
    return calls, answers


# --- the catalog ---

def test_catalog_covers_every_stage():
    c = catalog.load()
    served = {s for cat in c["categories"] for s in cat["stages"]}
    assert served == set(providers.STAGES)
    for cat in c["categories"]:
        assert sum(p.get("default", False) for p in cat["providers"]) == 1


def test_every_provider_has_links_and_steps():
    for cat in catalog.load()["categories"]:
        for p in cat["providers"]:
            assert p["name"] and p["used_for"] and p["free_tier"] and p["availability"]
            if p.get("default") and p["env"]:
                assert p["signup_url"].startswith("https://") and p["key_url"].startswith("https://")
                assert 2 <= len(p["how_to"]) <= 3 and p["test"]
            if not p.get("default"):
                assert p["availability"] == "verify availability"


def test_catalog_env_names_are_known_keys():
    for cat in catalog.load()["categories"]:
        for p in cat["providers"]:
            assert set(catalog.env_names(p)) <= set(config.KNOWN_KEYS)


# --- test calls ---

def test_key_sent_in_header_not_url(net):
    calls, _ = net
    _, gemini = catalog.for_stage("director")
    assert catalog.run_test(gemini, {"GEMINI_API_KEY": FAKE_KEY}).ok
    assert FAKE_KEY not in calls[0]["url"]
    assert calls[0]["headers"]["x-goog-api-key"] == FAKE_KEY


def test_rejected_key_message_has_no_key(net):
    _, answers = net
    answers["googleapis"] = FakeResponse(401)
    _, gemini = catalog.for_stage("director")
    r = catalog.run_test(gemini, {"GEMINI_API_KEY": FAKE_KEY})
    assert not r.ok and "rejected" in r.message and FAKE_KEY not in r.message


def test_gemini_400_is_a_rejection_with_provider_reason(net):
    # Real Gemini answers a bad key with 400 and this body (seen on 2026-11-25).
    _, answers = net
    answers["googleapis"] = FakeResponse(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
        "message": f"API key not valid. Please pass a valid API key. ({FAKE_KEY})"}})
    _, gemini = catalog.for_stage("director")
    r = catalog.run_test(gemini, {"GEMINI_API_KEY": FAKE_KEY})
    assert not r.ok and "key rejected" in r.message and "API key not valid" in r.message
    assert FAKE_KEY not in r.message


def test_cloudflare_checks_success_flag(net):
    _, answers = net
    answers["cloudflare"] = FakeResponse(200, {"success": False})
    _, cf = catalog.for_stage("keyframes")
    assert not catalog.run_test(cf, {"CF_ACCOUNT_ID": "acc123", "CF_API_TOKEN": "tok-123456789"}).ok


def test_kaggle_uses_basic_auth(net):
    calls, _ = net
    _, kg = catalog.for_stage("motion")
    catalog.run_test(kg, {"KAGGLE_USERNAME": "me", "KAGGLE_KEY": "k-123456789"})
    assert calls[0]["auth"] == ("me", "k-123456789")


# --- .env writing ---

def test_write_env_replaces_and_keeps_other_lines():
    config.ENV_PATH.write_text("# my notes\nGEMINI_API_KEY=old\nOTHER=1\n", encoding="utf-8")
    setup.write_env({"GEMINI_API_KEY": "new-key-123", "HF_TOKEN": "hf_abcdefgh"})
    text = config.ENV_PATH.read_text(encoding="utf-8")
    assert text == "# my notes\nGEMINI_API_KEY=new-key-123\nOTHER=1\nHF_TOKEN=hf_abcdefgh\n"


# --- the wizard ---

def answers(*items):
    it = iter(items)
    return lambda prompt: next(it)


def test_setup_saves_a_key_that_passes(net, capsys):
    setup.run_setup(only=["text"], ask=answers(), ask_secret=answers(FAKE_KEY))
    assert config.get_key("GEMINI_API_KEY") == FAKE_KEY
    out = capsys.readouterr().out
    assert "Saved to your .env" in out
    assert FAKE_KEY not in out                     # never printed


def test_setup_does_not_save_a_failing_key(net, capsys):
    _, ans = net
    ans["googleapis"] = FakeResponse(403)
    setup.run_setup(only=["text"], ask=answers("n"), ask_secret=answers(FAKE_KEY))
    assert config.get_key("GEMINI_API_KEY") is None
    assert "Nothing was saved" in capsys.readouterr().out


def test_setup_skip_keeps_mock(net, capsys):
    setup.run_setup(only=["image"], ask=answers(""), ask_secret=answers())
    assert not config.ENV_PATH.exists()
    assert "stays in mock mode" in capsys.readouterr().out


def test_shared_key_asked_only_once(net):
    secrets = []

    def ask_secret(prompt):
        secrets.append(prompt)
        return FAKE_KEY
    setup.run_setup(only=["text", "tts"], ask=answers(), ask_secret=ask_secret)
    assert len(secrets) == 1                       # tts reuses the Gemini key


# --- keys table and fallback with no .env ---

def test_keys_with_no_env_lists_every_category_with_links(capsys):
    assert main(["keys"]) == 0
    out = capsys.readouterr().out
    for cat in catalog.load()["categories"]:
        assert cat["title"] in out
    assert "MISSING" in out
    assert "https://aistudio.google.com/apikey" in out
    assert "https://dash.cloudflare.com/profile/api-tokens" in out
    assert "python -m pipeline setup" in out


def test_real_mode_without_key_names_key_and_link():
    board = copy.deepcopy(sb.load())
    board["providers"]["keyframes"]["mode"] = "real"
    reason = providers.choose(board, "keyframes").reason
    assert "CF_ACCOUNT_ID, CF_API_TOKEN" in reason
    assert "https://dash.cloudflare.com/profile/api-tokens" in reason


def test_mock_pipeline_runs_with_no_keys(capsys):
    assert not config.ENV_PATH.exists()
    assert main(["validate"]) == 0 and main(["status"]) == 0


def test_saved_key_never_reaches_runlog(net):
    setup.run_setup(only=["text"], ask=answers(), ask_secret=answers(FAKE_KEY))
    runlog.append(module="director", stage="direct", error=f"bad request key={FAKE_KEY}")
    assert FAKE_KEY not in runlog.RUNLOG_PATH.read_text(encoding="utf-8")


def test_link_check_records_results(net):
    _, ans = net
    ans["kaggle.com"] = FakeResponse(403)
    c = catalog.load()
    rows = catalog.check_links(c)
    assert c["last_checked"] and rows
    kaggle = [r for r in rows if "kaggle.com" in r[1]]
    assert all("blocks automated" in r[2] for r in kaggle)
    json.dumps(c)  # still serializable
