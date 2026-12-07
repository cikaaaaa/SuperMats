"""PBR maps generated from a colour texture (offline, no AI).

From the colour image we estimate a height map (fine detail stands out,
large light/dark areas are ignored), and derive from it:

* normal map (OpenGL convention, as SketchUp uses: green points up)
* roughness map (a base value plus variation from the image)
* ambient occlusion (crevices are darker)

All filters wrap around the edges, so a seamless texture gives seamless
maps. Work is done one grayscale channel at a time to keep memory low.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter

from ..jobs import NO_JOB, Job
from .imaging import _clamp

MAP_KINDS = ("normal", "roughness", "height", "ao")

DEFAULTS = {
    "normal_strength": 3.0,  # 0..10
    "detail": 50.0,  # 0..100: how much fine detail drives the height
    "invert_height": False,
    "roughness_base": 0.7,  # 0..1
    "roughness_variation": 0.3,  # 0..1
    "invert_roughness": False,
    "ao_strength": 0.5,  # 0..1
}


def _params(raw: dict | None) -> dict:
    p = dict(DEFAULTS)
    p.update({k: v for k, v in (raw or {}).items() if k in DEFAULTS})
    return p


def _blur_wrapped(arr: np.ndarray, radius: float) -> np.ndarray:
    """Gaussian blur that wraps around the edges (keeps tiling).

    Large radii are blurred on a smaller copy and scaled back up: the
    result is the same to the eye and many times faster on 4K-8K maps.
    """
    if radius < 0.5:
        return arr
    h, w = arr.shape
    factor = max(1, int(radius // 6))
    if factor > 1:
        small = Image.fromarray(arr.astype(np.float32), "F").resize(
            (max(4, w // factor), max(4, h // factor)), Image.Resampling.BOX
        )
        blurred = _blur_wrapped(np.asarray(small, dtype=np.float32), radius / factor)
        up = Image.fromarray(blurred, "F").resize((w, h), Image.Resampling.BICUBIC)
        return np.asarray(up, dtype=np.float32)
    pad = int(min(radius * 3, min(arr.shape) - 1))
    padded = np.pad(arr, pad, mode="wrap")
    lo, hi = float(padded.min()), float(padded.max())
    scale = 255.0 / (hi - lo) if hi > lo else 1.0
    img = Image.fromarray(((padded - lo) * scale).astype(np.uint8), "L")
    blurred = np.asarray(img.filter(ImageFilter.GaussianBlur(radius)), dtype=np.float32)
    return blurred[pad : -pad or None, pad : -pad or None] / scale + lo


def _normalize(arr: np.ndarray) -> np.ndarray:
    # Percentiles from a sample: sorting 64 million values would be slow.
    step = max(1, int(np.sqrt(arr.size / 250_000)))
    lo, hi = np.percentile(arr[::step, ::step], (1, 99))
    if hi - lo < 1e-6:
        return np.full_like(arr, 0.5)
    out = arr - lo
    out *= 1.0 / (hi - lo)
    return np.clip(out, 0.0, 1.0, out=out)


def height_map(img: Image.Image, p: dict) -> np.ndarray:
    lum = np.asarray(img.convert("L"), dtype=np.float32) / 255.0
    size = max(lum.shape)
    detail = _clamp(p["detail"], 0, 100) / 100.0
    # High-pass: remove large shading so only surface detail remains.
    high = lum - _blur_wrapped(lum, max(2.0, size / 24))
    height = _normalize(high) * detail + _normalize(lum) * (1 - detail)
    height = _blur_wrapped(height, max(0.6, size / 2048))  # tame pixel noise
    height = _normalize(height)
    return 1.0 - height if p["invert_height"] else height


def normal_map(height: np.ndarray, p: dict) -> Image.Image:
    strength = _clamp(p["normal_strength"], 0, 10) * 4.0
    # Central differences with wrap-around; rows grow downwards in images.
    dx = (np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)) * 0.5
    dy = (np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)) * 0.5
    # Scale so the look does not depend on resolution (reference: 1024 px).
    scale = strength * max(height.shape) / 1024.0
    nx = -dx * scale
    ny = dy * scale  # OpenGL: +Y (green) points up
    del dx, dy
    inv = 1.0 / np.sqrt(nx * nx + ny * ny + 1.0)
    rgb = np.empty((*height.shape, 3), dtype=np.uint8)
    rgb[..., 0] = ((nx * inv) * 127.5 + 127.5).astype(np.uint8)
    rgb[..., 1] = ((ny * inv) * 127.5 + 127.5).astype(np.uint8)
    rgb[..., 2] = (inv * 127.5 + 127.5).astype(np.uint8)
    return Image.fromarray(rgb, "RGB")


def roughness_map(img: Image.Image, p: dict) -> Image.Image:
    lum = _normalize(np.asarray(img.convert("L"), dtype=np.float32))
    if p["invert_roughness"]:
        lum = 1.0 - lum
    base = _clamp(p["roughness_base"], 0, 1)
    variation = _clamp(p["roughness_variation"], 0, 1)
    # Darker areas (dirt, pores, grooves) are rougher.
    rough = np.clip(base + variation * (0.5 - lum), 0.0, 1.0)
    return Image.fromarray((rough * 255 + 0.5).astype(np.uint8), "L")


def ao_map(height: np.ndarray, p: dict) -> Image.Image:
    strength = _clamp(p["ao_strength"], 0, 1)
    cavity = np.clip(_blur_wrapped(height, max(2.0, max(height.shape) / 96)) - height, 0.0, 1.0)
    ao = 1.0 - strength * np.clip(cavity * 4.0, 0.0, 1.0)
    return Image.fromarray((ao * 255 + 0.5).astype(np.uint8), "L")


def to_image(arr: np.ndarray) -> Image.Image:
    return Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "L")


def generate(
    img: Image.Image,
    raw_params: dict | None,
    kinds=MAP_KINDS,
    job: Job = NO_JOB,
    height: np.ndarray | None = None,
    roughness: np.ndarray | None = None,
) -> dict:
    """Returns {kind: PIL image} for the requested map kinds.

    height / roughness (0..1 arrays): known shape and shine, e.g. from a
    material generator, used instead of being estimated from the colours.
    """
    p = _params(raw_params)
    rgb = img.convert("RGB")
    maps: dict[str, Image.Image] = {}
    job.progress(0.05, "height")
    if height is None:
        height = height_map(rgb, p)
    elif p["invert_height"]:
        height = 1.0 - height
    if "height" in kinds:
        maps["height"] = to_image(height)
    if "normal" in kinds:
        job.progress(0.35, "normal")
        maps["normal"] = normal_map(height, p)
    if "ao" in kinds:
        job.progress(0.6, "ambient occlusion")
        maps["ao"] = ao_map(height, p)
    if "roughness" in kinds:
        job.progress(0.75, "roughness")
        maps["roughness"] = roughness_map(rgb, p) if roughness is None else to_image(roughness)
    return maps


def shaded_preview(color: Image.Image, maps: dict) -> Image.Image:
    """Colour lit from the top-left through the normal map, times AO."""
    rgb = np.asarray(color.convert("RGB"), dtype=np.float32) / 255.0
    if "normal" in maps:
        n = np.asarray(maps["normal"], dtype=np.float32) / 127.5 - 1.0
        light = np.array([-0.45, 0.55, 0.70], dtype=np.float32)
        light /= np.linalg.norm(light)
        shade = np.clip(n @ light, 0.0, 1.0) * 0.8 + 0.25
        rgb = rgb * shade[..., None]
    if "ao" in maps:
        rgb = rgb * (np.asarray(maps["ao"], dtype=np.float32)[..., None] / 255.0)
    return Image.fromarray((np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB")
