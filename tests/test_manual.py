"""Manual assets: copied in without overwriting, shots pointed at them, one log line each."""

import json

import pytest

from pipeline.core import runlog
from pipeline.scenes import manual


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "assets/manual").mkdir(parents=True)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.jpg").write_bytes(b"picture")
    (src / "c.mp4").write_bytes(b"clip")
    (src / "y.jpg").write_bytes(b"young")
    assets = [{"shot": "S01", "kind": "image", "file": "assets/manual/images/p1.jpg", "source_file": "a.jpg", "provider": "gemini-app"},
              {"shot": "S01", "kind": "clip", "file": "assets/manual/veo/s1.mp4", "source_file": "c.mp4", "provider": "veo"},
              {"shot": "S02", "kind": "dissolve_from", "file": "assets/manual/images/y.jpg", "source_file": "y.jpg", "provider": "gemini-app"},
              {"shot": "S02", "kind": "alternate", "file": "assets/manual/veo/alt.mp4", "source_file": "c.mp4", "provider": "veo"}]
    (root / manual.MAPPING).write_text(json.dumps({"assets": assets}), encoding="utf-8")
    log = tmp_path / "runs.jsonl"
    monkeypatch.setattr(runlog, "RUNLOG_PATH", log)
    board = {"shots": [{"id": "S01", "status": "draft", "framing": {"16:9": 0.4}}, {"id": "S02", "status": "draft"}]}
    return root, src, board, log


def test_import_points_shots_at_copies_and_logs(setup):
    root, src, board, log = setup
    rows = manual.import_assets(board, {"image": src, "clip": src}, root=root)
    s1, s2 = board["shots"]
    assert s1["keyframe_image"] == "assets/manual/images/p1.jpg" and s1["clip_file"] == "assets/manual/veo/s1.mp4"
    assert "framing" not in s1 and s1["status"] == "approved"
    assert s2["dissolve_from_image"] == "assets/manual/images/y.jpg" and "clip_file" not in s2
    assert (root / "assets/manual/veo/alt.mp4").read_bytes() == b"clip"
    lines = runlog.read(log)
    assert len(lines) == 4 and all(l["params"]["provider"] == "manual" for l in lines)
    assert {l["params"]["source"] for l in lines} == {"gemini-app", "veo"}
    assert all(r["copy"] == "copied" for r in rows)
    again = manual.import_assets(board, {"image": src, "clip": src}, root=root)
    assert all(r["copy"] == "same" for r in again)


def test_never_overwrites_a_different_file(setup):
    root, src, board, _ = setup
    dest = root / "assets/manual/images/p1.jpg"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"something else")
    with pytest.raises(manual.ManualError, match="not overwriting"):
        manual.import_assets(board, {"image": src, "clip": src}, root=root)
    assert dest.read_bytes() == b"something else"
