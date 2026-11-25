"""Step 5: character reference sheets. Runs in a temporary copy of the project."""

import base64
import io
import json
import shutil

import pytest
from PIL import Image

from pipeline.cli import main
from pipeline.core import imagegen, paths, runlog
from pipeline.core import storyboard as sb
from pipeline.characters import sheets

REAL_ROOT = sb.ROOT


ORIGINAL_REFS = {"R1": "references/R1_adult.png", "R2": "references/R2_young.png",
                 "R3": "references/R3_mother_children.png", "R4": "references/R4_host_family.png"}


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A throwaway project root in a known clean state, whatever the real project contains:
    all characters draft with their original reference paths, a fresh ETHICS.md."""
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    monkeypatch.setattr(paths, "CHARACTERS", tmp_path / "outputs" / "characters")
    data = json.loads((REAL_ROOT / "storyboard.json").read_text(encoding="utf-8"))
    for c in data["characters"]:
        c.update(reference=ORIGINAL_REFS[c["id"]], reference_hash=None, status="draft")
    (tmp_path / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "ETHICS.md").write_text("# Ethics\n\n## Reference image provenance\n\n## Labelling\n",
                                        encoding="utf-8")
    (tmp_path / "references").mkdir()
    return tmp_path


def run(project, *args):
    return main(["--storyboard", str(project / "storyboard.json"), *args])


def board(project):
    return sb.load(project / "storyboard.json")


def char(project, cid):
    return next(c for c in board(project)["characters"] if c["id"] == cid)


def put_image(path, color=(200, 120, 60)):
    Image.new("RGB", (64, 64), color).save(path)


# --- import ---

def test_import_approves_existing_and_reports_missing(project, capsys):
    put_image(project / "references" / "R1_adult.png")
    assert run(project, "characters", "--import") == 0
    out = capsys.readouterr().out
    assert "R1: approved references/R1_adult.png" in out
    assert "R2: missing: put the image at references/R2_young.png" in out
    r1 = char(project, "R1")
    assert r1["status"] == "approved" and len(r1["reference_hash"]) == 64
    assert char(project, "R2")["status"] == "draft"


def test_import_writes_provenance_once(project):
    put_image(project / "references" / "R1_adult.png")
    run(project, "characters", "--import")
    run(project, "characters", "--import")              # idempotent
    ethics = (project / "ETHICS.md").read_text(encoding="utf-8")
    assert ethics.count("<!-- ref:R1 -->") == 1
    assert "SOURCE AND TERMS: fill in" in ethics


def test_import_notices_a_replaced_image(project, capsys):
    img = project / "references" / "R1_adult.png"
    put_image(img)
    run(project, "characters", "--import")
    put_image(img, color=(10, 10, 10))
    run(project, "characters", "--import")
    assert "image changed since last import" in capsys.readouterr().out


# --- mock generation (the Done-when check) ---

def test_mock_generate_makes_placeholder_and_logs(project, capsys):
    assert run(project, "characters", "--id", "R1") == 0
    r1 = char(project, "R1")
    assert r1["status"] == "generated" and r1["reference"].startswith("outputs/characters/R1_")
    img = Image.open(project / r1["reference"])
    assert img.size == (768, 1024)
    (line,) = runlog.read()
    assert line["module"] == "characters" and line["shot_id"] == "R1" and line["model"] == "mock"
    assert line["cache_hit"] is False


def test_second_run_is_a_cache_hit(project, capsys):
    run(project, "characters", "--id", "R1")
    run(project, "characters", "--id", "R1")
    assert [l["cache_hit"] for l in runlog.read()] == [False, True]


def test_description_change_regenerates(project):
    run(project, "characters", "--id", "R1")
    first = char(project, "R1")["reference"]
    b = board(project)
    b["characters"][0]["description"] += ", red scarf"
    sb.save(b, project / "storyboard.json")
    run(project, "characters", "--id", "R1")
    assert char(project, "R1")["reference"] != first


def test_approved_is_protected_without_force(project, capsys):
    run(project, "characters", "--id", "R1")
    run(project, "approve", "R1")
    assert run(project, "characters", "--id", "R1") == 1
    assert "Use --force" in capsys.readouterr().out
    assert run(project, "characters", "--id", "R1", "--force") == 0
    assert char(project, "R1")["status"] == "generated"


def test_redo_then_generate_regenerates(project):
    run(project, "characters", "--id", "R1")
    run(project, "redo", "R1")
    run(project, "characters", "--id", "R1")
    assert [l["cache_hit"] for l in runlog.read()] == [False, False]
    assert char(project, "R1")["status"] == "generated"


def test_all_generates_four(project):
    assert run(project, "characters", "--id", "all") == 0
    assert {c["status"] for c in board(project)["characters"]} == {"generated"}


def test_prompt_uses_description_and_constraints():
    b = sb.load()
    p = sheets.character_prompt(b, b["characters"][2])
    assert "white netela" in p and "no readable text" in p


def test_generated_character_without_file_is_invalid(project):
    run(project, "characters", "--id", "R1")
    (project / char(project, "R1")["reference"]).unlink()
    with pytest.raises(sb.StoryboardError, match="generated, but"):
        board(project)


# --- real provider, faked Cloudflare ---

def png_b64():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode()


class Resp:
    def __init__(self, status, body):
        self.status_code, self._b, self.text = status, body, json.dumps(body)

    def json(self):
        return self._b


@pytest.fixture
def cloudflare(monkeypatch, project):
    monkeypatch.setenv("CF_ACCOUNT_ID", "acc0123456789")
    monkeypatch.setenv("CF_API_TOKEN", "cf-token-secret-123")
    b = board(project)
    b["providers"]["characters"]["mode"] = "real"
    sb.save(b, project / "storyboard.json")
    queue, sent = [], []

    def fake_post(url, timeout=None, **kw):
        sent.append({"url": url, **kw})
        return queue.pop(0)
    monkeypatch.setattr(imagegen, "http", fake_post)
    return queue, sent


def test_real_flux2_sends_multipart_and_saves_png(project, cloudflare):
    queue, sent = cloudflare
    queue.append(Resp(200, {"success": True, "result": {"image": png_b64()}}))
    assert run(project, "characters", "--id", "R3") == 0
    req = sent[0]
    assert req["url"].endswith("/accounts/acc0123456789/ai/run/@cf/black-forest-labs/flux-2-klein-4b")
    assert req["headers"]["Authorization"] == "Bearer cf-token-secret-123"
    assert req["files"]["width"] == (None, "768") and "netela" in req["files"]["prompt"][1]
    r3 = char(project, "R3")
    assert Image.open(project / r3["reference"]).format == "PNG"
    assert "cf-token-secret-123" not in runlog.RUNLOG_PATH.read_text(encoding="utf-8")


def test_reference_images_sent_as_input_image_fields(tmp_path):
    ref = tmp_path / "r.png"
    Image.new("RGB", (2000, 1000)).save(ref)
    flux = imagegen.CloudflareFlux({"model": "@cf/black-forest-labs/flux-2-klein-4b",
                                    "endpoint": "x/{account_id}/", "params": {}})
    req = imagegen.ImageRequest("p", 512, 512, 1, "S03", references=[ref, ref])
    files = flux._request_kwargs(req)["files"]
    assert set(files) >= {"input_image_0", "input_image_1"}
    shrunk = Image.open(io.BytesIO(files["input_image_0"][1]))
    assert max(shrunk.size) == imagegen.REF_MAX_SIDE      # downscaled before upload


def test_quota_stops_cleanly(project, cloudflare, capsys):
    queue, sent = cloudflare
    queue.append(Resp(429, {"success": False, "errors": [{"message": "daily free allocation of neurons exceeded"}]}))
    assert run(project, "characters", "--id", "R1") == 1
    assert len(sent) == 1                                   # not retried
    assert "QuotaExceeded" in capsys.readouterr().out
    assert char(project, "R1")["status"] == "draft"


def test_schnell_uses_json_prompt_only():
    flux = imagegen.CloudflareFlux({"model": "@cf/black-forest-labs/flux-1-schnell",
                                    "endpoint": "x/{account_id}/", "params": {"steps": 20}})
    kw = flux._request_kwargs(imagegen.ImageRequest("p" * 3000, 512, 512, 1, "x"))
    assert set(kw["json"]) == {"prompt", "steps"} and kw["json"]["steps"] == 8
    assert len(kw["json"]["prompt"]) == 2048
