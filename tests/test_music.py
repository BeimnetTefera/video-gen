"""Step 7: music candidates, choosing, the Kaggle hand-off and the notebook."""

import copy
import json
import zipfile

import pytest

from pipeline import ROOT
from pipeline.audio import music, radio_cut
from pipeline.core import merge, paths, runlog, tools
from pipeline.core import storyboard as sb

needs_ffmpeg = pytest.mark.skipif(not tools.which("ffmpeg"), reason="FFmpeg not installed")


@pytest.fixture
def board():
    b = copy.deepcopy(sb.load())
    b["providers"]["music"]["params"].pop("chosen", None)
    b["providers"]["music"]["params"]["chosen"] = None
    return b


@pytest.fixture
def outdirs(tmp_path, monkeypatch):
    for name in ("MUSIC", "SHOTS", "NARRATION", "SUBTITLES", "FILM"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    return tmp_path


# --- inputs and hash ---

def test_hash_covers_caption_bpm_and_cues(board):
    h = music.music_hash(board)
    for change in (lambda b: b["providers"]["music"]["params"].update(bpm=70),
                   lambda b: b["providers"]["music"]["params"].update(caption="solo krar"),
                   lambda b: b["music_cues"][0].update(end_s=17)):
        b2 = copy.deepcopy(board)
        change(b2)
        assert music.music_hash(b2) != h


def test_choice_does_not_change_the_hash(board):
    h = music.music_hash(board)
    board["providers"]["music"]["params"]["chosen"] = 2
    assert music.music_hash(board) == h


def test_fixed_seeds(board):
    assert music.seeds(board) == [7001, 7002, 7003]


# --- mock beds and choosing ---

@needs_ffmpeg
def test_mock_makes_three_full_length_candidates(board, outdirs):
    cands = music.make_mock(board)
    assert [c.id for c in cands] == ["mock-c1", "mock-c2", "mock-c3"]
    assert all(c.duration_s == pytest.approx(85, abs=0.1) for c in cands)
    assert [l["cache_hit"] for l in runlog.read() if l["stage"] == "music"] == [False] * 3
    music.make_mock(board)
    assert [l["cache_hit"] for l in runlog.read() if l["stage"] == "music"][-3:] == [True] * 3


@needs_ffmpeg
def test_choose_records_pick_and_experiment(board, outdirs, tmp_path):
    music.make_mock(board)
    exp = tmp_path / "EXPERIMENTS.md"
    exp.write_text("# Experiments\n\n## E-03 earlier\n", encoding="utf-8")
    pick = music.choose(board, "mock-c2", "warmest piano, quiet krar", experiments=exp)
    assert pick.id == "mock-c2" and board["providers"]["music"]["params"]["chosen"] == "mock-c2"
    text = exp.read_text(encoding="utf-8")
    assert "## E-04 Score choice: mock-c2" in text and "warmest piano, quiet krar" in text
    assert music.chosen(board).id == "mock-c2"


def test_choose_needs_existing_candidate_and_reason(board, outdirs):
    with pytest.raises(music.MusicError, match="doesn't exist"):
        music.choose(board, "mock-c1", "x")


@needs_ffmpeg
def test_choose_needs_a_reason(board, outdirs):
    music.make_mock(board)
    with pytest.raises(music.MusicError, match="Say why"):
        music.choose(board, "mock-c1", "  ")


@needs_ffmpeg
def test_real_candidate_beats_mock(board, outdirs):
    music.make_mock(board)
    real = paths.MUSIC / f"music_{music.music_hash(board)}_c1_s7001.wav"
    real.write_bytes((paths.MUSIC / f"mock_music_{music.music_hash(board)}_c1_s7001.wav").read_bytes())
    assert music.library(board)[0].id == "kaggle-c1"


# --- merge-kaggle ---

def make_download(tmp_path, board, extra=None):
    h = music.music_hash(board)
    z = tmp_path / "twenty_birr_music.zip"
    line = {"ts": "2026-11-26T10:00:00+00:00", "module": "audio", "stage": "music", "shot_id": "c1",
            "model": "ACE-Step 1.5", "params": {"gpu": "Tesla T4"}, "seed": 7001, "latency_s": 12.5,
            "gpu_minutes": 0.21, "cost_estimate_usd": 0.0, "status": "ok", "error": None, "cache_hit": False,
            "output": f"outputs/music/music_{h}_c1_s7001.flac"}
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr(f"outputs/music/music_{h}_c1_s7001.flac", b"fLaC fake audio")
        zf.writestr("outputs/music/notes.txt", b"ignored")
        zf.writestr("runs.jsonl", json.dumps(line) + "\n")
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return z, h


def test_merge_copies_outputs_and_log_once(board, outdirs, tmp_path):
    z, h = make_download(tmp_path, board)
    r = merge.merge(z)
    assert r["copied"] == [f"music/music_{h}_c1_s7001.flac"] and r["log_lines"] == 1
    assert (paths.MUSIC / f"music_{h}_c1_s7001.flac").is_file()
    assert not (paths.MUSIC / "notes.txt").exists()
    again = merge.merge(z)
    assert again["copied"] == [] and again["log_lines"] == 0          # idempotent
    line = [l for l in runlog.read() if l["stage"] == "music"][0]
    assert line["gpu_minutes"] == 0.21 and line["seed"] == 7001


def test_merge_refuses_zip_slip(board, outdirs, tmp_path):
    z, _ = make_download(tmp_path, board, extra={"../../evil.txt": b"x"})
    with pytest.raises(merge.MergeError, match="Unsafe path"):
        merge.merge(z)


# --- the notebook ---

def test_notebook_is_up_to_date():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_notebooks", ROOT / "notebooks" / "build_notebooks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    committed = (ROOT / "notebooks" / "ace_step_music.ipynb").read_text(encoding="utf-8")
    assert committed == mod.render(mod.music_notebook()), "run: python notebooks/build_notebooks.py"


def test_notebook_hash_equals_pipeline_hash(board):
    nb = json.loads((ROOT / "notebooks" / "ace_step_music.ipynb").read_text(encoding="utf-8"))
    cell = next(c for c in nb["cells"] if "pipeline-hash" in c["metadata"].get("tags", []))
    ns = {}
    exec("".join(cell["source"]), ns)
    assert ns["music_hash"](board) == music.music_hash(board)
    assert ns["seeds"](board) == music.seeds(board)


# --- radio cut uses the chosen score ---

@needs_ffmpeg
def test_radio_mix_uses_chosen_score(board, outdirs, tmp_path):
    music.make_mock(board)
    music.choose(board, "mock-c3", "test", experiments=tmp_path / "none.md")
    manifest = {"lines": []}
    args = radio_cut.mix_args(board, manifest, tmp_path / "mix.wav")
    assert any(a.endswith("_c3_s7003.wav") for a in args)
    assert "aevalsrc" not in " ".join(args)


# --- mandatory rule: no music under the narration ---

def test_voice_windows_pad_and_merge():
    lines = [{"start_s": 25, "duration_s": 8.42}, {"start_s": 31, "duration_s": 4.2},   # overlapping (real S05/S06)
             {"start_s": 59, "duration_s": 2.3}, {"start_s": 70, "duration_s": None}]   # missing line: ignored
    w = music.voice_windows(lines)
    assert w == [(24.85, 35.35), (58.85, 61.45)]


def test_gate_is_zero_inside_and_one_far_away():
    w = [(10.0, 12.0)]
    assert music.gate_value(11.0, w) == 0.0
    assert music.gate_value(10.0, w) == 0.0 and music.gate_value(12.0, w) == 0.0
    assert music.gate_value(9.8, w) == pytest.approx(0.5)            # halfway down the 0.4 s fade
    assert music.gate_value(5.0, w) == 1.0 and music.gate_value(13.0, w) == 1.0


def _mean_db(ffmpeg, wav, start, dur):
    import re, subprocess
    r = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-ss", str(start), "-t", str(dur), "-i", str(wav),
                        "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=60)
    m = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", r.stderr)
    return float("-inf") if not m or m.group(1) == "-inf" else float(m.group(1))


@needs_ffmpeg
def test_measured_music_is_silent_under_every_line(board, outdirs, tmp_path):
    """Render the real mix (tone bed + silent mock narration) and measure it."""
    import subprocess
    from pipeline.audio import narration
    board["providers"]["narration"]["mode"] = "mock"
    narration.generate(board)
    manifest = narration.write_manifest(board)
    wav = tmp_path / "mix.wav"
    subprocess.run(radio_cut.mix_args(board, manifest, wav), check=True, capture_output=True,
                   stdin=subprocess.DEVNULL, timeout=120)
    ff = tools.which("ffmpeg")
    windows = music.voice_windows(manifest["lines"])
    for a, b in windows:                                   # inside every narration line: silence
        if b - a > 0.6:
            assert _mean_db(ff, wav, a + 0.2, b - a - 0.4) < -85, f"music audible under narration {a}-{b}"
    # Between S06 and S07 the underscore cue is playing and nobody speaks: music must be there.
    gap_start = next(b for a, b in windows if a < 33 < b) + music.VOICE_FADE_S + 0.05
    assert _mean_db(ff, wav, gap_start, 0.3) > -50



# --- library: legacy choice, cutting, importing with credit, Hugging Face ---

@needs_ffmpeg
def test_legacy_numeric_choice_still_resolves(board, outdirs):
    music.make_mock(board)
    board["providers"]["music"]["params"]["chosen"] = 2
    assert music.chosen(board).id == "mock-c2"


@needs_ffmpeg
def test_cut_start_goes_into_the_mix(board, outdirs, tmp_path):
    music.make_mock(board)
    music.choose(board, "mock-c1", "start later", start_at_s=12.5, experiments=tmp_path / "x.md")
    args = radio_cut.mix_args(board, {"lines": []}, tmp_path / "m.wav")
    i = args.index("-ss")
    assert args[i + 1] == "12.5" and args[i + 2] == "-i" and args[i + 3].endswith("_c1_s7001.wav")
    with pytest.raises(music.MusicError, match="past the end"):
        music.choose(board, "mock-c1", "too late", start_at_s=200, experiments=tmp_path / "x.md")


def _tiny_audio(path):
    import subprocess
    subprocess.run([tools.which("ffmpeg"), "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "sine=f=330:d=3", str(path)], check=True, stdin=subprocess.DEVNULL, timeout=60)
    return path


@needs_ffmpeg
def test_import_needs_licence_title_and_artist(board, outdirs, tmp_path):
    src = _tiny_audio(tmp_path / "song.mp3")
    with pytest.raises(music.MusicError, match="licence"):
        music.import_track(board, src, "T", "A", "", "")
    with pytest.raises(music.MusicError, match="Title and artist"):
        music.import_track(board, src, " ", "A", "", "cc-by")
    with pytest.raises(music.MusicError, match="Describe the licence"):
        music.import_track(board, src, "T", "A", "", "other")
    with pytest.raises(music.MusicError, match="Not an audio file"):
        music.import_track(board, tmp_path / "notes.txt", "T", "A", "", "cc-by")


@needs_ffmpeg
def test_imported_track_is_credited_and_disclosure_stays_true(board, outdirs, tmp_path):
    from pipeline.mixer import credits
    assert credits.disclosure(board).endswith("voice and music.")
    src = _tiny_audio(tmp_path / "song.mp3")
    t = music.import_track(board, src, "Quiet Morning", "Some Artist", "https://example.org/quiet", "cc-by")
    assert t.source == "import" and t.ai is False and t.id.startswith("import-")
    music.choose(board, t.id, "fits the ending", experiments=tmp_path / "x.md")
    assert credits.disclosure(board) == "This film was made with AI-generated images, video and voice."
    lines = credits.end_card(board)
    credit = [l for l in lines if l["role"] == "credit"][0]
    assert "Quiet Morning" in credit["text"] and "Some Artist" in credit["text"] and "example.org/quiet" in credit["text"]
    assert "CC BY" in credit["text"]
    again = music.import_track(board, src, "Quiet Morning", "Some Artist", "https://example.org/quiet", "cc-by")
    assert again.id == t.id and len([x for x in music.library(board) if x.source == "import"]) == 1


class _FakeJob:
    def __init__(self, result):
        self._r = result

    def result(self, timeout=None):
        if isinstance(self._r, Exception):
            raise self._r
        return self._r


class _FakeClient:
    calls = []

    def __init__(self, result):
        self._r = result

    def submit(self, *args, api_name=None):
        _FakeClient.calls.append((args, api_name))
        return _FakeJob(self._r)


@needs_ffmpeg
def test_hf_generation_is_cached_and_listed(board, outdirs, tmp_path, monkeypatch):
    audio = _tiny_audio(tmp_path / "space_out.mp3")
    _FakeClient.calls = []
    monkeypatch.setattr(music, "_hf_client", lambda token: _FakeClient([str(audio)] + [None] * 37))
    t = music.generate_hf(board, "solo krar, slow", 30, 7101)
    assert t.source == "hf" and t.ai and t.prompt == "solo krar, slow"
    args, api = _FakeClient.calls[0]
    assert api == "/generation_wrapper" and args[4] == "solo krar, slow" and args[13] == "7101" and args[15] == 30
    music.generate_hf(board, "solo krar, slow", 30, 7101)
    assert len(_FakeClient.calls) == 1                                   # second time: cache hit


def test_hf_quota_becomes_quota_exceeded(board, outdirs, monkeypatch):
    from pipeline.core import retry
    err = RuntimeError("You have exceeded your ZeroGPU quota (180s requested vs. 178s left).")
    monkeypatch.setattr(music, "_hf_client", lambda token: _FakeClient(err))
    with pytest.raises(retry.QuotaExceeded):
        music.generate_hf(board, "x", 30, 1)


def test_final_disclosure_drops_music_when_the_film_has_none(board):
    from pipeline.mixer import credits
    board["providers"]["music"]["params"]["chosen"] = None
    assert credits.disclosure(board).endswith("voice and music.")                # the plan
    assert credits.disclosure(board, final=True).endswith("video and voice.")    # the export
