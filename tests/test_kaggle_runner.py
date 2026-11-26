"""The Kaggle runner, with the kaggle command line tool faked."""

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from pipeline.core import kaggle_runner as kr
from pipeline.core import paths
from pipeline.core import storyboard as sb

REAL_ROOT = sb.ROOT


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    for name in ("KEYFRAMES", "SHOTS", "TMP", "MUSIC"):
        monkeypatch.setattr(paths, name, tmp_path / "outputs" / name.lower())
    data = json.loads((REAL_ROOT / "storyboard.json").read_text(encoding="utf-8"))
    for _s in data["shots"]:   # the real project's own picture choices aren't part of these tests
        _s.pop("keyframe_image", None)
        _s.pop("clip_file", None)
        _s.pop("clip_in_s", None)
        _s.pop("dissolve_from_image", None)
        _s.pop("framing", None)
        _s["status"] = "draft"
    data["providers"]["keyframes"]["mode"] = "mock"
    (tmp_path / "references").mkdir()
    for c in data["characters"]:
        c["reference"], c["reference_crop"] = f"references/{c['id']}.png", None
        Image.new("RGB", (32, 32), (90, 90, 90)).save(tmp_path / c["reference"])
    (tmp_path / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    from pipeline.scenes import keyframes
    b = sb.load(tmp_path / "storyboard.json")
    keyframes.generate(b)
    monkeypatch.setenv("KAGGLE_USERNAME", "filmmaker")
    monkeypatch.setenv("KAGGLE_KEY", "secretkey1234567890")
    monkeypatch.setattr(kr, "_exe", lambda: ["kaggle"])
    monkeypatch.setattr(kr.time, "sleep", lambda s: None)
    return tmp_path, b


class FakeCli:
    def __init__(self, statuses=("running", "complete"), dataset_exists=False):
        self.calls, self.statuses, self.exists = [], list(statuses), dataset_exists
        self.pushed_meta, self.dataset_files = None, None

    def __call__(self, cmd, **kw):
        args = cmd[1:]
        self.calls.append(args)
        out, code = "", 0
        if args[:2] == ["datasets", "status"]:
            out, code = ("ready", 0) if self.exists else ("404 Not Found", 1)
        elif args[:2] in (["datasets", "create"], ["datasets", "version"]):
            folder = Path(args[args.index("-p") + 1])
            self.dataset_files = sorted(p.name for p in folder.iterdir())
            self.exists, out = True, "Dataset is being created"
        elif args[:2] == ["kernels", "push"]:
            folder = Path(args[args.index("-p") + 1])
            self.pushed_meta = json.loads((folder / "kernel-metadata.json").read_text(encoding="utf-8"))
            out = "Kernel version 1 successfully pushed. Your key secretkey1234567890"
        elif args[:2] == ["kernels", "status"]:
            st = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            out = f'filmmaker/twenty-birr-wan-shots has status "{st}"'
        elif args[:2] == ["kernels", "output"]:
            dest = Path(args[args.index("-p") + 1]) / "outputs" / "shots" / "wan"
            dest.mkdir(parents=True)
            (dest / "S03_16x9_0123456789ab.mp4").write_bytes(b"fake mp4")
            (dest.parent.parent.parent / "runs.jsonl").write_text(json.dumps({
                "ts": "2026-11-25T20:00:00+00:00", "module": "scenes", "stage": "wan_clip", "shot_id": "S03",
                "status": "ok"}) + "\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, code, out, "")


def test_no_key_explains_where_to_get_one(project, monkeypatch):
    for n in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        monkeypatch.delenv(n, raising=False)
    with pytest.raises(kr.KaggleError, match="kaggle.com/settings"):
        kr.credentials()


def test_send_uploads_flat_inputs_and_starts_the_wan_notebook_on_t4(project, monkeypatch):
    tmp, b = project
    fake = FakeCli()
    monkeypatch.setattr(kr, "run_cli", fake)
    kid = kr.push("wan", b, tmp / "storyboard.json")
    assert kid == "filmmaker/twenty-birr-wan-shots"
    assert ["datasets", "create"] == fake.calls[1][:2]                       # new dataset
    assert "storyboard.json" in fake.dataset_files and "keyframes_manifest.json" in fake.dataset_files
    assert len([f for f in fake.dataset_files if f.endswith(".png")]) == 10   # 5 WAN shots x 2 ratios
    m = fake.pushed_meta
    assert m["code_file"] == "wan_shots.ipynb" and m["enable_gpu"] == "true" and m["enable_internet"] == "true"
    assert m["machine_shape"] == "NvidiaTeslaT4" and m["dataset_sources"] == ["filmmaker/twenty-birr-inputs"]
    push = next(c for c in fake.calls if c[:2] == ["kernels", "push"])
    assert push[push.index("--accelerator") + 1] == "NvidiaTeslaT4"


def test_second_send_versions_the_dataset(project, monkeypatch):
    tmp, b = project
    fake = FakeCli(dataset_exists=True)
    monkeypatch.setattr(kr, "run_cli", fake)
    kr.push("wan", b, tmp / "storyboard.json")
    assert any(c[:2] == ["datasets", "version"] for c in fake.calls)


def test_run_waits_then_merges_the_clip_and_log(project, monkeypatch):
    tmp, b = project
    fake = FakeCli(statuses=["queued", "running", "complete"])
    monkeypatch.setattr(kr, "run_cli", fake)
    said = []
    c = kr.run("wan", b, tmp / "storyboard.json", poll_s=0, say=said.append)
    assert c.status == "complete" and c.merged["copied"] == ["shots/S03_16x9_0123456789ab.mp4"]
    assert (paths.SHOTS / "wan" / "S03_16x9_0123456789ab.mp4").is_file()
    assert c.merged["log_lines"] == 1
    assert [s for s in said if "status" in s] == ["  status: queued", "  status: running", "  status: complete"]
    out = next(c for c in fake.calls if c[:2] == ["kernels", "output"])
    assert out[out.index("--file-pattern") + 1] == kr.OUTPUT_PATTERN      # never the whole working dir


def test_error_status_is_reported_without_fetching(project, monkeypatch):
    tmp, b = project
    fake = FakeCli(statuses=["error"])
    monkeypatch.setattr(kr, "run_cli", fake)
    c = kr.check("wan")
    assert c.done and c.status == "error" and c.merged is None
    assert not any(c[:2] == ["kernels", "output"] for c in fake.calls)


def test_keys_are_never_echoed(project, monkeypatch):
    fake = FakeCli()
    monkeypatch.setattr(kr, "run_cli", fake)
    tmp, b = project
    folder = tmp / "k"
    folder.mkdir()
    (folder / "kernel-metadata.json").write_text("{}", encoding="utf-8")
    out = kr.cli("kernels", "push", "-p", str(folder))
    assert "secretkey1234567890" not in out and "***" in out
