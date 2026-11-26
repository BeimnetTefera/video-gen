"""E-14: ways to make the 9:16 film from 16:9 pictures without losing what matters.

Run from the repo root:  ./.venv/Scripts/python outputs/experiments/vertical/make_vertical.py

For two stills (S12a, S07) and one Veo clip (S13a) it renders 9:16 versions with four methods:
  A crop      centre crop (what the pipeline does now)
  B fit_blur  whole picture in the middle, blurred enlarged copy fills top and bottom
  C pan       a 9:16 window glides across the picture (left to right) during the shot
  D big_fit   picture scaled to 1.6x the fit, sides trimmed, blurred fill above and below
Each test gets a side-by-side video (A | B | C | D) and a labelled still at the middle frame.
"""

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from pipeline.core import tools

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
FF = tools.which("ffmpeg")
W, H, FPS = 540, 960, 24
TESTS = [
    ("S12a_two_shot", ROOT / "assets/manual/images/part-15.jpg", 5.0),
    ("S07_wide_welcome", ROOT / "assets/manual/images/part-8.jpg", 5.0),
    ("S13a_veo_clip", ROOT / "assets/manual/veo/S13a_minibus_leaves.mp4", 6.0),
]
METHODS = ["crop", "fit_blur", "pan", "big_fit"]


def chain(method: str, dur: float) -> str:
    """Filter from input [0:v] (16:9) to a WxH 9:16 stream [v]."""
    n = int(dur * FPS)
    blur_bg = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
               f"boxblur=24:2,eq=brightness=-0.12:saturation=0.8[bg];")
    if method == "crop":
        return f"[0:v]scale=-2:{H},crop={W}:{H}[v]"
    if method == "fit_blur":
        return blur_bg + f"[0:v]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[v]"
    if method == "big_fit":
        return blur_bg + (f"[0:v]scale={int(W * 1.6)}:-2,crop={W}:ih[fg];"
                          f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v]")
    if method == "pan":   # window slides from the left edge to the right edge, eased
        e = f"(0.5-0.5*cos(PI*min(n/{n - 1},1)))"
        return f"[0:v]scale=-2:{H},crop={W}:{H}:x='(iw-{W})*{e}':y=0[v]"
    raise ValueError(method)


def render(src: Path, method: str, dur: float, out: Path) -> None:
    still = src.suffix.lower() in (".jpg", ".png")
    inp = ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur}", "-i", str(src)] if still else \
          ["-ss", "1.0", "-t", f"{dur}", "-i", str(src)]
    subprocess.run([FF, "-nostdin", "-y", "-loglevel", "error", *inp,
                    "-filter_complex", chain(method, dur) + ";[v]fps=24,format=yuv420p[o]", "-map", "[o]",
                    "-t", f"{dur}", "-c:v", "libx264", "-crf", "20", "-an", str(out)],
                   check=True, stdin=subprocess.DEVNULL)


def side_by_side(parts: list[Path], out: Path) -> None:
    args = [FF, "-nostdin", "-y", "-loglevel", "error"]
    for p in parts:
        args += ["-i", str(p)]
    gap = "".join(f"[{i}:v]pad={W + 12}:{H}:0:0:white[p{i}];" for i in range(len(parts)))
    args += ["-filter_complex", gap + "".join(f"[p{i}]" for i in range(len(parts))) + f"hstack=inputs={len(parts)}[v]",
             "-map", "[v]", "-c:v", "libx264", "-crf", "20", str(out)]
    subprocess.run(args, check=True, stdin=subprocess.DEVNULL)


def labelled_still(parts: list[Path], dur: float, out: Path) -> None:
    frames = []
    for p in parts:
        f = OUT / f"_{p.stem}.png"
        subprocess.run([FF, "-nostdin", "-y", "-loglevel", "error", "-ss", f"{dur * 0.7:.2f}", "-i", str(p),
                        "-frames:v", "1", str(f)], check=True, stdin=subprocess.DEVNULL)
        frames.append(Image.open(f).convert("RGB"))
        f.unlink()
    sheet = Image.new("RGB", (len(frames) * (W + 12), H + 70), "white")
    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except OSError:
        font = ImageFont.load_default()
    d = ImageDraw.Draw(sheet)
    for i, (fr, m) in enumerate(zip(frames, METHODS)):
        sheet.paste(fr, (i * (W + 12), 70))
        d.text((i * (W + 12) + 12, 18), f"{'ABCD'[i]}  {m}", fill="black", font=font)
    sheet.save(out, quality=88)


if __name__ == "__main__":
    for name, src, dur in TESTS:
        parts = []
        for m in METHODS:
            p = OUT / f"{name}_{m}.mp4"
            render(src, m, dur, p)
            parts.append(p)
        side_by_side(parts, OUT / f"{name}_compare.mp4")
        labelled_still(parts, dur, OUT / f"{name}_compare.jpg")
        print("made", name)
