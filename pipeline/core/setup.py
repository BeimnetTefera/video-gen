"""Bring your own key: the `setup` wizard and the `keys` table.

The studio never ships or uses the author's keys. Each user pastes their own
free keys here. A key is tested with a cheap call and written to the user's
local .env only if the test passes. Keys are never printed or logged.
"""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path
from typing import Callable

from pipeline import ROOT
from pipeline.core import catalog as cat_mod
from pipeline.core import config


# ---------- .env writing ----------

class UnsafeEnvError(Exception):
    pass


def _env_is_gitignored(env_path: Path) -> bool:
    if env_path.resolve().parent != ROOT.resolve():
        return True  # not inside the repo (e.g. a test folder)
    gi = ROOT / ".gitignore"
    return gi.is_file() and ".env" in {l.strip() for l in gi.read_text(encoding="utf-8").splitlines()}


def write_env(updates: dict[str, str], env_path: Path | None = None) -> None:
    """Set or replace NAME=value lines in .env, keeping every other line as it was."""
    env_path = Path(env_path or config.ENV_PATH)
    if not _env_is_gitignored(env_path):
        raise UnsafeEnvError(".env is not listed in .gitignore; refusing to write keys that could be committed")
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
    remaining = dict(updates)
    out = []
    for line in lines:
        name = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if name in remaining:
            out.append(f"{name}={remaining.pop(name)}")
        else:
            out.append(line)
    out += [f"{k}={v}" for k, v in remaining.items()]
    tmp = env_path.with_name(env_path.name + ".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, env_path)


# ---------- reading input ----------

_warned_visible = False


def read_secret(prompt: str) -> str:
    """Hidden input where the terminal supports it.

    Git Bash (mintty) often isn't a real console, so Python can't hide typing.
    In that case say so, and read the line normally.
    """
    global _warned_visible
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    if not _warned_visible:
        print("  (This terminal can't hide input, so the key will be visible as you paste it.\n"
              "   For hidden input use PowerShell, or run: winpty python -m pipeline setup)")
        _warned_visible = True
    print(prompt, end="", flush=True)
    return sys.stdin.readline().strip()


# ---------- the keys table ----------

def key_rows(do_test: bool = False, env_path: Path | None = None, catalog: dict | None = None) -> list[dict]:
    catalog = catalog or cat_mod.load()
    values = config.env_values(env_path)
    rows = []
    for cat in catalog["categories"]:
        p = cat_mod.default_provider(cat)
        names = cat_mod.env_names(p)
        found = {n: n in values for n in names}
        test = None
        if do_test or not names:   # local checks (FFmpeg) are free, always run them
            test = cat_mod.run_test(p, values)
        rows.append({"category": cat["title"], "stages": cat["stages"], "provider": p["name"],
                     "optional": p.get("optional", False), "found": found, "test": test,
                     "key_url": p.get("key_url"), "docs_url": p.get("docs_url"), "how_to": p["how_to"]})
    return rows


def _found_cell(row: dict) -> str:
    if not row["found"]:
        return "no key needed"
    return ", ".join(f"{n} {'set' if ok else 'MISSING'}" for n, ok in row["found"].items())


def _test_cell(row: dict) -> str:
    t = row["test"]
    if row["optional"] and row["found"] and not any(row["found"].values()):
        return "optional, not set"
    if t is None:
        return "-"
    return ("pass: " if t.ok else "FAIL: ") + t.message


def format_table(rows: list[dict]) -> str:
    table = [("category", "provider", "keys", "test")]
    for r in rows:
        name = r["category"] + (" (optional)" if r["optional"] else "")
        table.append((name, r["provider"], _found_cell(r), _test_cell(r)))
    widths = [max(len(t[i]) for t in table) for i in range(3)]
    lines = []
    for i, t in enumerate(table):
        lines.append("  ".join(c.ljust(w) for c, w in zip(t[:3], widths)) + "  " + t[3])
        if i == 0:
            lines.append("  ".join("-" * w for w in widths) + "  " + "-" * 4)

    todo = [r for r in rows if not r["optional"] and
            ((r["found"] and not all(r["found"].values())) or (r["test"] and not r["test"].ok))]
    if todo:
        lines.append("")
        lines.append("To unlock real mode:")
        for r in todo:
            where = r["key_url"] or r["docs_url"]
            stages = ", ".join(r["stages"]) or "optional"
            lines.append(f"  - {r['category']} ({stages}): {where}")
        lines.append("Then run: python -m pipeline setup")
    return "\n".join(lines)


def cmd_keys(args) -> int:
    if getattr(args, "check_links", False):
        c = cat_mod.load()
        for prov, url, result in cat_mod.check_links(c):
            print(f"{result[:3]:>4}  {prov:45.45}  {url}  {result[3:].strip()}")
        cat_mod.save(c)
        print(f"\nRecorded in providers_catalog.json (last_checked {c['last_checked']}).")
        return 0
    print(format_table(key_rows(do_test=getattr(args, "test", False))))
    return 0


# ---------- the wizard ----------

def run_setup(
    only: list[str] | None = None,
    env_path: Path | None = None,
    ask: Callable[[str], str] = input,
    ask_secret: Callable[[str], str] = read_secret,
    out: Callable[[str], None] = print,
    max_tries: int = 3,
) -> list[dict]:
    catalog = cat_mod.load()
    cats = [c for c in catalog["categories"] if not only or c["id"] in only]
    values = config.env_values(env_path)

    for i, cat in enumerate(cats, 1):
        p = cat_mod.default_provider(cat)
        names = cat_mod.env_names(p)
        out(f"\n[{i}/{len(cats)}] {cat['title']}" + (" (optional)" if p.get("optional") else ""))
        out(f"  Provider:  {p['name']}")
        out(f"  Used for:  {p['used_for']}")
        out(f"  Free tier: {p['free_tier']}")

        if not names:   # local tool, nothing to paste
            r = cat_mod.run_test(p, values)
            out(f"  {'OK' if r.ok else 'Not ready'}: {r.message}")
            if not r.ok:
                for step in p["how_to"]:
                    out(f"    - {step}")
            continue

        if all(n in values for n in names):
            r = cat_mod.run_test(p, values)
            if r.ok:
                out(f"  Already set and working ({r.message}).")
                continue
            out(f"  A key is saved but its test failed: {r.message}")

        out("  How to get it:")
        for n, step in enumerate(p["how_to"], 1):
            out(f"    {n}. {step}")
        if p.get("signup_url"):
            out(f"  Sign up: {p['signup_url']}")
        if p.get("key_url"):
            out(f"  Get key: {p['key_url']}")

        for attempt in range(1, max_tries + 1):
            new = {}
            for e in p["env"]:
                prompt = f"  Paste {e['label']} ({e['name']}), or press Enter to skip: "
                val = (ask_secret if e["secret"] else ask)(prompt).strip()
                if not val:
                    break
                new[e["name"]] = val
            if len(new) < len(names):
                out("  Skipped. This stage stays in mock mode.")
                break
            r = cat_mod.run_test(p, {**values, **new})
            if r.ok:
                write_env(new, env_path)
                values.update(new)
                out(f"  Saved to your .env ({r.message}).")
                break
            out(f"  Test failed: {r.message}. Nothing was saved.")
            if attempt < max_tries and ask("  Try again? [y/N] ").strip().lower() != "y":
                break

    rows = key_rows(do_test=True, env_path=env_path)
    out("\n" + format_table(rows))
    return rows


def cmd_setup(args) -> int:
    only = [args.category] if getattr(args, "category", None) else None
    try:
        run_setup(only=only)
    except (KeyboardInterrupt, EOFError):
        print("\nSetup stopped. Keys saved so far are kept.")
        return 130
    except UnsafeEnvError as e:
        print(e)
        return 1
    return 0
