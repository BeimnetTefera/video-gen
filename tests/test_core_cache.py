"""Step 3: cache hits, misses and the hash that drives them."""

import pytest

from pipeline.core import cache, runlog

INPUTS = {"prompt": "a minibus at dusk", "seed": 1004, "model": "flux", "params": {"steps": 4}}


def write_text(text):
    def gen(tmp):
        tmp.write_text(text, encoding="utf-8")
    return gen


# --- the hash ---

def test_hash_is_stable_and_order_independent():
    a = cache.input_hash(INPUTS)
    b = cache.input_hash({"params": {"steps": 4}, "model": "flux", "seed": 1004, "prompt": "a minibus at dusk"})
    assert a == b and len(a) == cache.HASH_LEN


@pytest.mark.parametrize("field,value", [("prompt", "a minibus at dawn"), ("seed", 1005),
                                         ("model", "flux2"), ("params", {"steps": 8})])
def test_any_input_change_changes_hash(field, value):
    assert cache.input_hash({**INPUTS, field: value}) != cache.input_hash(INPUTS)


def test_int_and_float_hash_the_same():
    assert cache.input_hash({"d": 5}) == cache.input_hash({"d": 5.0})


def test_reference_image_hashed_by_content(tmp_path):
    ref = tmp_path / "R1.png"
    ref.write_bytes(b"version one")
    h1 = cache.input_hash({**INPUTS, "refs": [ref]})
    ref.write_bytes(b"version two")   # same name, new image
    assert cache.input_hash({**INPUTS, "refs": [ref]}) != h1


def test_output_path_naming(tmp_path):
    p = cache.output_path(tmp_path, "S03_16x9", INPUTS, "png")
    assert p.name == f"S03_16x9_{cache.input_hash(INPUTS)}.png"


# --- get_or_generate ---

LOG = {"module": "scenes", "stage": "keyframes", "shot_id": "S03", "model": "mock", "seed": 1004}


def test_miss_then_hit(tmp_path):
    out = cache.output_path(tmp_path, "S03_16x9", INPUTS, "txt")
    first = cache.get_or_generate(out, write_text("frame"), log=LOG)
    second = cache.get_or_generate(out, write_text("SHOULD NOT RUN"), log=LOG)

    assert not first.cache_hit and second.cache_hit
    assert out.read_text(encoding="utf-8") == "frame"
    lines = runlog.read()
    assert [l["cache_hit"] for l in lines] == [False, True]
    assert all(l["shot_id"] == "S03" and l["status"] == "ok" for l in lines)


def test_force_regenerates(tmp_path):
    out = tmp_path / "S03.txt"
    cache.get_or_generate(out, write_text("v1"), log=LOG)
    r = cache.get_or_generate(out, write_text("v2"), log=LOG, force=True)
    assert not r.cache_hit and out.read_text(encoding="utf-8") == "v2"


def test_failure_leaves_no_file_and_is_logged(tmp_path):
    out = tmp_path / "S03.txt"

    def broken(tmp):
        tmp.write_text("half a file", encoding="utf-8")
        raise RuntimeError("model timed out")

    with pytest.raises(RuntimeError):
        cache.get_or_generate(out, broken, log=LOG)
    assert not out.exists()
    assert list(tmp_path.glob("*partial*")) == []    # temp file cleaned up
    (line,) = runlog.read()
    assert line["status"] == "error" and "model timed out" in line["error"]


def test_generator_extra_fields_are_logged(tmp_path):
    def gen(tmp):
        tmp.write_text("clip", encoding="utf-8")
        return {"gpu_minutes": 2.5}
    cache.get_or_generate(tmp_path / "S09.txt", gen, log=LOG)
    assert runlog.read()[0]["gpu_minutes"] == 2.5
