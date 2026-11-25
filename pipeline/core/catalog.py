"""providers_catalog.json: which free provider serves each stage, and how to get a key.

Provider facts (links, env names, test calls) are data in the catalog, not code,
because free offerings change often. This module reads the catalog, runs a
provider's cheap test call, and checks that every link still resolves.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import requests

from pipeline import ROOT
from pipeline.core import tools

CATALOG_PATH = ROOT / "providers_catalog.json"
TIMEOUT_S = 15
USER_AGENT = "the-20-birr-studio/0.1 (key and link check)"

# Indirection so tests can replace the network.
http = requests.request


def load(path: Path | None = None) -> dict:
    return json.loads(Path(path or CATALOG_PATH).read_text(encoding="utf-8"))


def save(catalog: dict, path: Path | None = None) -> None:
    Path(path or CATALOG_PATH).write_text(
        json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def default_provider(category: dict) -> dict:
    return next(p for p in category["providers"] if p.get("default"))


def for_stage(stage: str, catalog: dict | None = None) -> tuple[dict, dict]:
    """(category, default provider) that serves a pipeline stage."""
    catalog = catalog or load()
    for cat in catalog["categories"]:
        if stage in cat["stages"]:
            return cat, default_provider(cat)
    raise KeyError(f"no catalog category serves stage '{stage}'")


def env_names(provider: dict) -> list[str]:
    return [e["name"] for e in provider.get("env", [])]


# ---------- test calls ----------

@dataclass
class TestResult:
    ok: bool
    message: str


def _fill(template: str, values: dict[str, str]) -> str:
    return template.format_map(values)


def run_test(provider: dict, values: dict[str, str]) -> TestResult:
    """Run the provider's cheap test call with the given key values.

    The message never contains a key: only status codes and plain explanations.
    """
    test = provider.get("test")
    if not test:
        return TestResult(False, "no test call defined")

    if "local_command" in test:
        exe = test["local_command"][0]
        path = tools.which(exe)
        if not path:
            return TestResult(False, f"{exe} is not installed or not on PATH")
        try:
            out = subprocess.run([path, *test["local_command"][1:]], capture_output=True, text=True,
                                 timeout=TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as e:
            return TestResult(False, f"{exe} failed to run: {type(e).__name__}")
        first = (out.stdout or "").splitlines()[0] if out.stdout else ""
        return TestResult(out.returncode == 0, first[:60] or f"exit code {out.returncode}")

    missing = [n for n in env_names(provider) if not values.get(n)]
    if missing:
        return TestResult(False, f"missing {', '.join(missing)}")

    kwargs: dict = {"headers": {"User-Agent": USER_AGENT}, "timeout": TIMEOUT_S}
    for k, v in test.get("headers", {}).items():
        kwargs["headers"][k] = _fill(v, values)
    if "basic_auth" in test:
        kwargs["auth"] = tuple(_fill(v, values) for v in test["basic_auth"])
    try:
        resp = http(test["method"], _fill(test["url"], values), **kwargs)
    except requests.RequestException as e:
        return TestResult(False, f"couldn't reach {provider['name']} ({type(e).__name__})")

    code = resp.status_code
    if code == test.get("expect_status", 200):
        want = test.get("expect_json")
        if want:
            try:
                body = resp.json()
            except ValueError:
                return TestResult(False, f"HTTP {code} but the reply wasn't JSON")
            if any(body.get(k) != v for k, v in want.items()):
                return TestResult(False, f"HTTP {code} but the reply says the request failed")
        return TestResult(True, f"HTTP {code}, key accepted")
    if code in (400, 401, 403):
        why = _provider_reason(resp, values)
        return TestResult(False, f"HTTP {code}: key rejected" + (f" ({why})" if why else "") +
                          ". Check you copied all of it, and its permissions")
    if code == 404:
        return TestResult(False, "HTTP 404: account or endpoint not found. Check the account ID / username")
    if code == 429:
        return TestResult(False, "HTTP 429: rate limited. The key may be fine; try again in a minute")
    return TestResult(False, f"HTTP {code}: unexpected reply")


def _provider_reason(resp, values: dict[str, str]) -> str | None:
    """The provider's own short error text (Gemini, Cloudflare, Kaggle shapes), keys scrubbed."""
    try:
        body = resp.json()
    except ValueError:
        return None
    msg = None
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            msg = err.get("message")
        elif isinstance(err, str):
            msg = err
        if not msg and body.get("errors"):
            first = body["errors"][0]
            msg = first.get("message") if isinstance(first, dict) else str(first)
        msg = msg or body.get("message")
    if not msg:
        return None
    for v in values.values():
        if v and len(v) >= 4:
            msg = msg.replace(v, "***")
    return msg.strip().rstrip(".")[:100]


# ---------- link check ----------

LINK_FIELDS = ("signup_url", "key_url", "docs_url")


def check_links(catalog: dict) -> list[tuple[str, str, str]]:
    """GET every link and record the result in the catalog. Returns (provider, url, result) rows.

    Some sites (login pages, dashboards) answer automated requests with 403 or a
    redirect to sign-in; that is recorded as-is, since it still resolves in a browser.
    """
    rows = []
    for cat in catalog["categories"]:
        for p in cat["providers"]:
            p["link_check"] = {}
            for field in LINK_FIELDS:
                url = p.get(field)
                if not url:
                    continue
                try:
                    r = http("GET", url, headers={"User-Agent": USER_AGENT},
                             timeout=TIMEOUT_S, allow_redirects=True)
                    result = str(r.status_code)
                    if r.status_code in (401, 403, 429):
                        result += " (blocks automated checks; opens in a browser)"
                except requests.RequestException as e:
                    result = f"unreachable ({type(e).__name__})"
                p["link_check"][url] = result
                rows.append((p["name"], url, result))
    catalog["last_checked"] = date.today().isoformat()
    return rows
