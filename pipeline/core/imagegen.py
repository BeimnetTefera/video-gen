"""Image providers shared by Characters (reference sheets) and Scenes (keyframes).

mock: a grey PNG of the right size, labeled with what it stands for. Instant, free.
real: Cloudflare Workers AI FLUX. FLUX.2 models take multipart form input and up
      to 4 reference images (input_image_0..3); FLUX.1 schnell takes JSON, prompt only.

Model id, endpoint and size come from storyboard.json (providers.<stage>).
"""

from __future__ import annotations

import base64
import io
import textwrap
from dataclasses import dataclass
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

from pipeline.core import config, retry, runlog
from pipeline.core.providers import register

TIMEOUT_S = 120
MAX_REFERENCES = 4
REF_MAX_SIDE = 512   # reference images are downscaled before upload

http = requests.post  # indirection so tests can fake the network


@dataclass
class ImageRequest:
    prompt: str
    width: int
    height: int
    seed: int
    label: str                        # e.g. "R1 reference sheet" or "S03 16:9"
    references: list[Path] | None = None
    reference_crops: list[list[float] | None] | None = None   # per reference: [l, t, r, b] fractions


# ---------- mock ----------

class MockImages:
    mode = "mock"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def generate(self, req: ImageRequest, out: Path) -> dict:
        img = Image.new("RGB", (req.width, req.height), (128, 128, 128))
        d = ImageDraw.Draw(img)
        big = ImageFont.load_default(size=max(18, req.width // 14))
        small = ImageFont.load_default(size=max(12, req.width // 40))
        d.text((req.width / 2, req.height * 0.42), req.label, font=big, fill=(245, 245, 245), anchor="mm")
        d.text((req.width / 2, req.height * 0.42 + req.width // 10), "MOCK", font=small,
               fill=(220, 220, 220), anchor="mm")
        wrapped = textwrap.fill(req.prompt, width=max(30, req.width // 14))
        d.multiline_text((req.width * 0.06, req.height * 0.62), wrapped[:900], font=small, fill=(200, 200, 200))
        img.save(out, format="PNG")
        return {}


register("characters", "mock")(MockImages)
register("keyframes", "mock")(MockImages)


# ---------- Cloudflare Workers AI ----------

class CloudflareFlux:
    mode = "real"

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.account = config.get_key("CF_ACCOUNT_ID")
        self.token = config.get_key("CF_API_TOKEN")

    @property
    def multipart(self) -> bool:
        return "flux-2" in self.cfg["model"]

    def _url(self) -> str:
        base = self.cfg["endpoint"].replace("{account_id}", self.account or "")
        return base.rstrip("/") + "/" + self.cfg["model"]

    def _request_kwargs(self, req: ImageRequest) -> dict:
        headers = {"Authorization": f"Bearer {self.token}"}
        steps = self.cfg["params"].get("steps")
        if not self.multipart:
            body = {"prompt": req.prompt[:2048]}
            if steps:
                body["steps"] = min(int(steps), 8)
            return {"headers": headers, "json": body}
        fields = {"prompt": (None, req.prompt), "width": (None, str(req.width)),
                  "height": (None, str(req.height)), "seed": (None, str(req.seed))}
        if steps:
            fields["steps"] = (None, str(steps))
        side = int(self.cfg["params"].get("ref_max_side", REF_MAX_SIDE))
        crops = req.reference_crops or []
        for i, ref in enumerate((req.references or [])[:MAX_REFERENCES]):
            crop = crops[i] if i < len(crops) else None
            fields[f"input_image_{i}"] = (Path(ref).name, _shrink(Path(ref), side, crop), "image/png")
        return {"headers": headers, "files": fields}

    def _call(self, req: ImageRequest) -> bytes:
        resp = http(self._url(), timeout=TIMEOUT_S, **self._request_kwargs(req))
        msg = _cf_error(resp)
        if resp.status_code == 429 and any(w in msg.lower() for w in ("neuron", "daily", "quota", "limit exceeded")):
            raise retry.QuotaExceeded(f"Cloudflare free allowance used up: {msg}")
        if resp.status_code == 429:
            raise retry.RateLimited(f"Cloudflare HTTP 429: {msg}", retry.server_wait(resp, msg))
        if resp.status_code in (400, 401, 403, 404, 413):
            raise retry.PermanentError(f"Cloudflare HTTP {resp.status_code}: {msg}")
        if resp.status_code != 200:
            raise RuntimeError(f"Cloudflare HTTP {resp.status_code}: {msg}")
        data = resp.json()
        image = (data.get("result") or {}).get("image")
        if not data.get("success", True) or not image:
            raise retry.PermanentError(f"Cloudflare returned no image: {msg or data.get('errors')}")
        return base64.b64decode(image)

    def generate(self, req: ImageRequest, out: Path, log: dict | None = None) -> dict:
        def failed(attempt, err, wait):
            if log:
                runlog.append(**log, status="retry" if wait else "error",
                              error=f"attempt {attempt}: {type(err).__name__}: {err}")
        raw = retry.with_retries(lambda: self._call(req), on_failure=failed)
        Image.open(io.BytesIO(raw)).convert("RGB").save(out, format="PNG")
        return {}


register("characters", "real")(CloudflareFlux)
register("keyframes", "real")(CloudflareFlux)


def _shrink(path: Path, max_side: int = REF_MAX_SIDE, crop: list[float] | None = None) -> bytes:
    img = Image.open(path).convert("RGB")
    if crop:
        w, h = img.size
        l, t, r, b = crop
        img = img.crop((round(l * w), round(t * h), round(r * w), round(b * h)))
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _cf_error(resp) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200] if getattr(resp, "text", None) else ""
    errs = body.get("errors") or []
    if errs and isinstance(errs[0], dict):
        return str(errs[0].get("message", ""))[:200]
    return ""


def run(provider, req: ImageRequest, out: Path, log: dict) -> dict:
    """Call a provider; real providers also get the log context for their retry lines.
    (Latency is measured and logged by cache.get_or_generate.)"""
    return provider.generate(req, out, log) if provider.mode == "real" else provider.generate(req, out)
