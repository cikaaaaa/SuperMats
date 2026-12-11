"""Offline texture processing with Pillow and NumPy.

Every operation takes a PIL image and returns a new one; nothing here
touches files except :func:`open_image` and :func:`save_image`. A list of
"steps" (``[{"op": "resize", "width": 2048}, ...]``) is applied in order by
:func:`apply_steps`, so the panel can chain operations and preview them.
"""

from __future__ import annotations

import base64
import io
import math
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from ..ai import local as local_ai
from ..jobs import NO_JOB, Cancelled, Job
from . import tiling

# 16K x 16K: large enough for any texture we accept, small enough to refuse
# "decompression bomb" files.
Image.MAX_IMAGE_PIXELS = 16384 * 16384

DEFAULT_MAX_PX = 8192
OUTPUT_FORMATS = {"png": "PNG", "jpg": "JPEG"}
OPERATIONS = [
    "resize", "upscale", "adjust", "rotate", "flip", "crop", "seamless", "norepeat", "randomize",
]


class StepError(ValueError):
    """A step has invalid parameters (reported to the user as-is)."""


@dataclass
class Context:
    max_px: int = DEFAULT_MAX_PX
    preview: bool = False  # pixel-size steps are tracked, not applied
    logical_size: tuple[int, int] = (0, 0)
    limited: bool = False
    job: Job = NO_JOB
    span: tuple[float, float] = (0.0, 1.0)  # progress range of the current step
    notes: list[str] = field(default_factory=list)  # told to the user afterwards
    ai_used: str = ""  # "gpu" or "cpu" when Local AI ran
    # How much real-world area the result covers compared with the source
    # (crop and seamless trim it, no-repeat enlarges it). SketchUp scales the
    # material by this so the pattern keeps its real size.
    world_scale: tuple[float, float] = (1.0, 1.0)


# ---------------------------------------------------------------- files


def open_image(path: str) -> Image.Image:
    with Image.open(path) as src:
        img = ImageOps.exif_transpose(src)
        img.load()
    return normalize_mode(img)


_preview_cache: dict[tuple, tuple[Image.Image, tuple[int, int]]] = {}


def open_preview(path: str, max_side: int) -> tuple[Image.Image, tuple[int, int]]:
    """Small copy of an image for previews, plus the full image size.

    JPEGs are decoded at reduced size (much faster), and the result is
    cached while the file is unchanged, so moving a slider is quick.
    """
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_mtime_ns, st.st_size, max_side)
    cached = _preview_cache.get(key)
    if cached:
        return cached[0].copy(), cached[1]
    with Image.open(path) as src:
        w, h = src.size
        # EXIF orientations 5-8 swap width and height.
        swapped = src.getexif().get(0x0112, 1) in (5, 6, 7, 8)
        src.draft("RGB", (max_side, max_side))  # no-op for non-JPEG files
        img = ImageOps.exif_transpose(src)
        img.load()
    small = fit_within(normalize_mode(img), max_side)
    oriented = (h, w) if swapped else (w, h)
    _preview_cache.clear()  # keep one image: the one being edited
    _preview_cache[key] = (small, oriented)
    return small.copy(), oriented


def normalize_mode(img: Image.Image) -> Image.Image:
    """RGBA when the image has transparency, RGB otherwise."""
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    if has_alpha:
        img = img.convert("RGBA")
        if img.getchannel("A").getextrema() == (255, 255):
            return img.convert("RGB")
        return img
    if img.mode in ("I;16", "I;16B", "I;16L", "I"):
        arr = np.asarray(img, dtype=np.float32)
        peak = max(float(arr.max()), 1.0)
        img = Image.fromarray(np.clip(arr * (255.0 / peak), 0, 255).astype(np.uint8), "L")
    return img.convert("RGB")


def choose_format(requested: str | None, source_path: str | None, img: Image.Image) -> str:
    fmt = (requested or "auto").lower().lstrip(".")
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt == "auto":
        ext = (source_path or "").rsplit(".", 1)[-1].lower()
        fmt = "jpg" if ext in ("jpg", "jpeg") and img.mode != "RGBA" else "png"
    if fmt not in OUTPUT_FORMATS:
        raise StepError(f"Unsupported output format: {requested}")
    return fmt


def save_image(img: Image.Image, path: str, fmt: str, quality: int = 90) -> None:
    if fmt == "jpg":
        if img.mode == "RGBA":  # JPEG has no transparency: flatten on white
            background = Image.new("RGB", img.size, (255, 255, 255))
            background.paste(img, mask=img.getchannel("A"))
            img = background
        q = int(_clamp(quality, 10, 100))
        # No optimize=True: it is slow and fails on very large images
        # ("Suspension not allowed here").
        img.convert("RGB").save(path, "JPEG", quality=q, subsampling=0 if q >= 90 else 2)
    else:
        # Large PNGs: lighter compression saves seconds for a few % in size.
        level = 3 if img.width * img.height > 4_000_000 else 6
        img.save(path, "PNG", compress_level=level)


def data_url(img: Image.Image) -> str:
    buf = io.BytesIO()
    if img.mode == "RGBA":
        img.save(buf, "PNG")
        mime = "image/png"
    else:
        img.convert("RGB").save(buf, "JPEG", quality=85)
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def fit_within(img: Image.Image, max_side: int) -> Image.Image:
    w, h = img.size
    if max(w, h) <= max_side:
        return img.copy()
    scale = max_side / float(max(w, h))
    return img.resize(
        (max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS
    )


# ---------------------------------------------------------------- helpers


def _clamp(value: Any, lo: float, hi: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError) as exc:
        raise StepError(f"Expected a number, got {value!r}") from exc
    if math.isnan(v):
        raise StepError("Expected a number")
    return max(lo, min(hi, v))


def _split_alpha(img: Image.Image) -> tuple[Image.Image, Image.Image | None]:
    if img.mode == "RGBA":
        return img.convert("RGB"), img.getchannel("A")
    return img, None


def _join_alpha(rgb: Image.Image, alpha: Image.Image | None) -> Image.Image:
    if alpha is None:
        return rgb
    if alpha.size != rgb.size:
        alpha = alpha.resize(rgb.size, Image.Resampling.LANCZOS)
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return out


def _target_size(w: int, h: int, params: dict) -> tuple[int, int]:
    width, height = params.get("width"), params.get("height")
    if width is None and height is None:
        side = params.get("max_side")
        if side is None:
            raise StepError("Resize needs a width, a height or a max_side")
        side = int(_clamp(side, 1, 65536))
        scale = side / float(max(w, h))
        return max(1, round(w * scale)), max(1, round(h * scale))
    if width is not None and height is not None and not params.get("keep_aspect", True):
        return int(_clamp(width, 1, 65536)), int(_clamp(height, 1, 65536))
    if width is not None:
        nw = int(_clamp(width, 1, 65536))
        return nw, max(1, round(h * nw / float(w)))
    nh = int(_clamp(height, 1, 65536))
    return max(1, round(w * nh / float(h))), nh


def _limit(size: tuple[int, int], ctx: Context) -> tuple[int, int]:
    w, h = size
    if max(w, h) <= ctx.max_px:
        return size
    ctx.limited = True
    scale = ctx.max_px / float(max(w, h))
    return max(1, int(w * scale)), max(1, int(h * scale))


# ---------------------------------------------------------------- operations


def resize(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    size = _limit(_target_size(*ctx.logical_size, params), ctx)
    ctx.logical_size = size
    if ctx.preview:
        return img
    return img.resize(size, Image.Resampling.LANCZOS)


UPSCALE_QUALITIES = ("basic", "auto", "ai")
# Largest 4x AI result kept in memory before it is resized to the target.
AI_MAX_PIXELS = 12288 * 12288


def upscale(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    """Upscale. quality: "basic" (Lanczos + sharpening), "ai" (Local AI) or
    "auto" (Local AI when it can run here, otherwise Basic)."""
    factor = _clamp(params.get("factor", 2), 1, 8)
    w, h = ctx.logical_size
    size = _limit((round(w * factor), round(h * factor)), ctx)
    ctx.logical_size = size
    quality = str(params.get("quality") or "basic").lower()
    if quality not in UPSCALE_QUALITIES:
        raise StepError(f"Unknown upscale quality: {quality}")
    enhance = _clamp(params.get("enhance", 0), 0, 100) / 100.0
    tileable = bool(params.get("tileable", True))
    if ctx.preview or size == img.size:
        out = img
    else:
        out = None
        if quality != "basic":
            try:
                out = _ai_upscale(img, size, params, ctx)
            except Cancelled:
                raise
            except local_ai.LocalAIUnavailable as exc:
                reason = str(exc)
            except Exception as exc:  # noqa: BLE001 - AI must never break processing
                local_ai.log.exception("Local AI upscale failed")
                reason = f"AI upscale failed ({exc.__class__.__name__})"
            if out is None:
                ctx.notes.append(f"{reason}. Used Basic upscale instead.")
        if out is None:
            out = _basic_upscale(img, size, params)
    if enhance:
        # Radii are set for the full-size result; a preview is smaller, so
        # they shrink with it and the preview shows about the same effect.
        scale = out.width / max(1, size[0])
        out = enhance_detail(out, enhance, max(1.0, factor) * scale, tileable)
    return out


def enhance_detail(
    img: Image.Image, amount: float, pixel: float, tileable: bool = True
) -> Image.Image:
    """Sharpens and brings out detail after an upscale.

    amount: 0..1. pixel: how many output pixels one source pixel became
    (the scale at which the upscale softened the texture). Two unsharp masks:
    a fine one for crisp edges and small detail, and a wider, gentler one
    for local contrast ("clarity"). A small threshold keeps flat areas and
    noise from turning grainy. With tileable, the texture wraps around at
    the edges while filtering so seamless textures stay seamless.
    """
    if amount <= 0:
        return img
    rgb, alpha = _split_alpha(img)
    rgb = rgb.convert("RGB")
    fine = max(0.5, 0.6 * pixel)
    wide = max(1.5, 4.0 * pixel)
    margin = int(math.ceil(3 * wide)) + 2
    if tileable and margin < min(rgb.size):
        w, h = rgb.size
        pad = ((margin, margin), (margin, margin), (0, 0))
        padded = Image.fromarray(np.pad(np.asarray(rgb), pad, mode="wrap"))
    else:
        margin = 0
        padded = rgb
    out = padded.filter(ImageFilter.UnsharpMask(radius=wide, percent=int(45 * amount), threshold=2))
    out = out.filter(ImageFilter.UnsharpMask(radius=fine, percent=int(160 * amount), threshold=2))
    if margin:
        out = out.crop((margin, margin, margin + w, margin + h))
    return _join_alpha(out, alpha)


def _ai_upscale(img: Image.Image, size: tuple[int, int], params: dict, ctx: Context) -> Image.Image:
    rgb, alpha = _split_alpha(img)
    src = rgb.convert("RGB")
    # Keep the 4x intermediate within memory; shrink the input if needed.
    if src.width * src.height * 16 > AI_MAX_PIXELS:
        shrink = math.sqrt(AI_MAX_PIXELS / (src.width * src.height * 16))
        src = src.resize(
            (max(1, int(src.width * shrink)), max(1, int(src.height * shrink))),
            Image.Resampling.LANCZOS,
        )
    big = local_ai.upscale4x(
        np.asarray(src),
        device=str(params.get("device") or "auto"),
        job=ctx.job,
        span=ctx.span,
        tileable=bool(params.get("tileable", True)),
    )
    out = Image.fromarray(big, "RGB")
    del big
    if out.size != size:
        out = out.resize(size, Image.Resampling.LANCZOS)
    ctx.ai_used = local_ai.current_device() or "ai"
    if alpha is not None:
        alpha = alpha.resize(size, Image.Resampling.LANCZOS)
    return _join_alpha(out, alpha)


def _basic_upscale(img: Image.Image, size: tuple[int, int], params: dict) -> Image.Image:
    rgb, alpha = _split_alpha(img)
    rgb = rgb.resize(size, Image.Resampling.LANCZOS)
    amount = _clamp(params.get("sharpen", 60), 0, 200) / 100.0
    if amount:
        # 3x3 sharpening kernel: runs in Pillow's C code, several times
        # faster than an unsharp mask on 4K-8K images.
        k = 0.25 * amount
        rgb = rgb.filter(ImageFilter.Kernel((3, 3), [0, -k, 0, -k, 1 + 4 * k, -k, 0, -k, 0], 1, 0))
    return _join_alpha(rgb, alpha)


def _shift_hue(rgb: Image.Image, degrees: float) -> Image.Image:
    """Rotates hue while keeping brightness, as one colour matrix (fast)."""
    if not degrees:
        return rgb
    th = math.radians(degrees)
    c, s = math.cos(th), math.sin(th)
    matrix = (
        0.213 + c * 0.787 - s * 0.213,
        0.715 - 0.715 * c - 0.715 * s,
        0.072 - 0.072 * c + 0.928 * s,
        0,
        0.213 - 0.213 * c + 0.143 * s,
        0.715 + 0.285 * c + 0.140 * s,
        0.072 - 0.072 * c - 0.283 * s,
        0,
        0.213 - 0.213 * c - 0.787 * s,
        0.715 - 0.715 * c + 0.715 * s,
        0.072 + 0.928 * c + 0.072 * s,
        0,
    )
    return rgb.convert("RGB", matrix)


def adjust(img: Image.Image, params: dict, _ctx: Context) -> Image.Image:
    """brightness / contrast / saturation in -100..100, hue in -180..180."""
    rgb, alpha = _split_alpha(img)
    for key, enhancer in (
        ("brightness", ImageEnhance.Brightness),
        ("contrast", ImageEnhance.Contrast),
        ("saturation", ImageEnhance.Color),
    ):
        value = _clamp(params.get(key, 0), -100, 100)
        if value:
            rgb = enhancer(rgb).enhance(1.0 + value / 100.0)
    rgb = _shift_hue(rgb, _clamp(params.get("hue", 0), -180, 180))
    return _join_alpha(rgb, alpha)


def rotate(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    angle = int(_clamp(params.get("angle", 90), -360, 360)) % 360
    transposes = {
        90: Image.Transpose.ROTATE_270,  # clockwise
        180: Image.Transpose.ROTATE_180,
        270: Image.Transpose.ROTATE_90,
    }
    if angle == 0:
        return img
    if angle not in transposes:
        raise StepError("Rotate supports 90, 180 and 270 degrees")
    if angle != 180:
        ctx.logical_size = (ctx.logical_size[1], ctx.logical_size[0])
    return img.transpose(transposes[angle])


def flip(img: Image.Image, params: dict, _ctx: Context) -> Image.Image:
    direction = params.get("direction", "horizontal")
    if direction == "horizontal":
        return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if direction == "vertical":
        return img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    raise StepError("Flip direction must be horizontal or vertical")


def crop(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    """Crop by fractions of the image (0..1) so previews and full images match."""
    left = _clamp(params.get("left", 0), 0, 1)
    top = _clamp(params.get("top", 0), 0, 1)
    right = _clamp(params.get("right", 1), 0, 1)
    bottom = _clamp(params.get("bottom", 1), 0, 1)
    if right - left < 0.01 or bottom - top < 0.01:
        raise StepError("The crop area is too small")
    lw, lh = ctx.logical_size
    ctx.logical_size = (max(1, round(lw * (right - left))), max(1, round(lh * (bottom - top))))
    _scale_world(ctx, right - left, bottom - top)
    w, h = img.size
    box = (
        round(w * left),
        round(h * top),
        max(round(w * right), round(w * left) + 1),
        max(round(h * bottom), round(h * top) + 1),
    )
    return img.crop(box)


def _scale_world(ctx: Context, sx: float, sy: float) -> None:
    ctx.world_scale = (ctx.world_scale[0] * sx, ctx.world_scale[1] * sy)


def _seed(params: dict) -> int:
    return int(_clamp(params.get("seed", 1), 0, 2**31 - 1))


def _prepare(img: Image.Image, params: dict) -> tuple[np.ndarray, str]:
    """Array for tiling work, with even lighting and spot reduction applied."""
    arr, mode = tiling.to_array(img)
    arr = tiling.even_lighting(arr, _clamp(params.get("lighting", 60), 0, 100) / 100.0)
    arr = tiling.reduce_spots(arr, _clamp(params.get("spots", 0), 0, 100) / 100.0, in_place=True)
    return arr, mode


def seamless(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    """Make the texture tile without visible joins.

    mode "smart" (default): even out the lighting across the whole image,
    then join opposite edges along the least visible path (see
    :mod:`tiling`). The join can be moved with offset_x / offset_y (0..1).
    The result is smaller by the overlap; the material shrinks to match so
    the pattern keeps its real size. Modes "organic" and "blend" are the
    older edge blends and keep the size.
    """
    mode = params.get("mode", "smart")
    if mode == "smart":
        return _smart_seamless(img, params, ctx)
    return _blend_seamless(img, params)


def _smart_seamless(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    overlap = _clamp(params.get("blend", 25), 5, 50) / 100.0 * 0.6
    w, h = img.size
    if w < 16 or h < 16:
        return img.copy()
    ox, oy = max(4, round(w * overlap)), max(4, round(h * overlap))
    keep_x, keep_y = (w - ox) / w, (h - oy) / h
    lw, lh = ctx.logical_size
    ctx.logical_size = (max(1, round(lw * keep_x)), max(1, round(lh * keep_y)))
    _scale_world(ctx, keep_x, keep_y)
    arr, mode = _prepare(img, params)
    dx = int(_clamp(params.get("offset_x", 0), 0, 1) * w)
    dy = int(_clamp(params.get("offset_y", 0), 0, 1) * h)
    if dx or dy:
        arr = np.roll(arr, (-dy, -dx), axis=(0, 1))
    out = tiling.make_tileable(arr, job=ctx.job, pixels=(ox, oy))
    return tiling.from_array(out, mode)


# Largest side of a no-repeat texture (memory: about 1 GB while it is built).
NOREPEAT_MAX_PX = 4096


def norepeat(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    """A larger texture without obvious repeats, made from pieces of this one.

    factor: how much larger (1.5-3x each way). The material grows by the same
    factor, so the pattern keeps its real size but repeats far less often.
    """
    factor = _clamp(params.get("factor", 2), 1.25, 3)
    w, h = img.size
    lw, lh = ctx.logical_size
    limit = min(ctx.max_px, NOREPEAT_MAX_PX)
    scale = min(factor, limit / max(lw, lh))
    if scale < factor:
        ctx.limited = True
    ctx.logical_size = (max(1, round(lw * scale)), max(1, round(lh * scale)))
    _scale_world(ctx, scale, scale)
    arr, mode = _prepare(img, params)
    out = tiling.synthesize(
        arr, scale, seed=_seed(params), job=ctx.job, span=ctx.span,
        max_side=max(img.size) * 3 if ctx.preview else limit,
    )
    return tiling.from_array(out, mode)


def _blend_seamless(img: Image.Image, params: dict) -> Image.Image:
    """Older edge blend, kept for "organic" and "blend" modes.

    The image is blended with a copy shifted by half its size. Near the
    edges the shifted copy is used: its edges come from the middle of the
    original, so opposite edges continue into each other. In the middle the
    original is kept, which hides the shifted copy's own seam.
    """
    blend = _clamp(params.get("blend", 25), 5, 50) / 100.0
    w, h = img.size
    if w < 8 or h < 8:
        return img.copy()

    def ramp(n: int) -> np.ndarray:
        dist = np.minimum(np.arange(n), np.arange(n)[::-1]).astype(np.float32)
        r = np.clip(dist / max(1.0, blend * n), 0.0, 1.0)
        return r * r * (3 - 2 * r)  # smoothstep

    weight = np.outer(ramp(h), ramp(w))
    if params.get("mode", "blend") == "organic":
        weight = _organic(weight, _seed(params))
    # One channel at a time: an 8K image needs ~256 MB per float channel
    # instead of ~1 GB for all of them at once.
    channels = []
    for band in img.split():
        arr = np.asarray(band, dtype=np.float32)
        shifted = np.roll(arr, (h // 2, w // 2), axis=(0, 1))
        arr = arr - shifted
        arr *= weight
        arr += shifted
        arr += 0.5
        np.clip(arr, 0, 255, out=arr)
        channels.append(Image.fromarray(arr.astype(np.uint8), "L"))
        del arr, shifted
    return Image.merge(img.mode, channels)


def _organic(weight: np.ndarray, seed: int) -> np.ndarray:
    """Turns the straight blend bands into irregular, noisy borders.

    Straight bands leave a visible cross where the shifted copy shows; an
    uneven border follows the texture's own variation and is much harder to
    spot.
    """
    h, w = weight.shape
    rng = np.random.default_rng(seed)
    noise = Image.fromarray(
        (rng.random((max(2, h // 32), max(2, w // 32))) * 255).astype(np.uint8), "L"
    )
    noise = np.asarray(noise.resize((w, h), Image.Resampling.BICUBIC), dtype=np.float32) / 255.0
    # Push the threshold of the blend around by up to +-35 %.
    shaped = np.clip((weight - 0.5) * 1.6 + (noise - 0.5) * 0.7 + 0.5, 0.0, 1.0)
    # Keep the outermost edges fully from the shifted copy so tiling stays exact.
    edge = weight < 0.02
    shaped[edge] = 0.0
    return shaped * shaped * (3 - 2 * shaped)


def randomize(img: Image.Image, params: dict, ctx: Context) -> Image.Image:
    """A subtle, repeatable variation (same seed gives the same result).

    Colour, brightness and contrast shift a little, and the pattern is
    offset (wrapping around, so a tiling texture still tiles). With
    allow_flip the image may also be mirrored.
    """
    strength = _clamp(params.get("strength", 50), 0, 100) / 100.0
    rng = np.random.default_rng(int(_clamp(params.get("seed", 1), 0, 2**31 - 1)))
    if params.get("allow_flip", True) and rng.random() < 0.5:
        img = flip(img, {"direction": "horizontal" if rng.random() < 0.5 else "vertical"}, ctx)
    w, h = img.size
    dx, dy = rng.random(), rng.random()
    arr = np.roll(np.asarray(img), (int(dy * h), int(dx * w)), axis=(0, 1))
    img = Image.fromarray(arr, img.mode)
    return adjust(
        img,
        {
            "hue": rng.uniform(-8, 8) * strength,
            "brightness": rng.uniform(-12, 12) * strength,
            "contrast": rng.uniform(-8, 8) * strength,
            "saturation": rng.uniform(-15, 15) * strength,
        },
        ctx,
    )


STEPS: dict[str, Callable[[Image.Image, dict, Context], Image.Image]] = {
    "resize": resize,
    "upscale": upscale,
    "adjust": adjust,
    "rotate": rotate,
    "flip": flip,
    "crop": crop,
    "seamless": seamless,
    "norepeat": norepeat,
    "randomize": randomize,
}


def apply_steps(
    img: Image.Image, steps: list | None, ctx: Context, allow_empty: bool = False
) -> Image.Image:
    """Applies the steps in order. allow_empty: only convert the format."""
    steps = [] if steps is None and allow_empty else steps
    if not isinstance(steps, list) or (not steps and not allow_empty):
        raise StepError("Choose at least one change")
    if len(steps) > 20:
        raise StepError("Too many steps")
    if ctx.logical_size == (0, 0):
        ctx.logical_size = img.size
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or step.get("op") not in STEPS:
            raise StepError(f"Unknown processing step: {step!r}")
        ctx.span = (index / (len(steps) + 1), (index + 1) / (len(steps) + 1))
        ctx.job.progress(ctx.span[0], step["op"])
        img = STEPS[step["op"]](img, step, ctx)
        if not ctx.preview:
            ctx.logical_size = img.size
    if not ctx.preview:
        # Never write more than the maximum texture size from Settings.
        limited = _limit(img.size, ctx)
        if limited != img.size:
            img = img.resize(limited, Image.Resampling.LANCZOS)
        ctx.logical_size = img.size
    return img
