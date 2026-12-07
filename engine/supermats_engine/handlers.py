"""RPC methods exposed to the SketchUp extension."""

from __future__ import annotations

import os
import platform
import re
import sys
import time
import uuid

from . import __version__
from .ai import local as local_ai
from .jobs import NO_JOB, Job
from .library import Library, LibraryError
from .ops import generators, imaging, pbr
from .providers import registry

try:  # Pillow errors for unreadable or oversized images
    from PIL import Image as _Image

    _IMAGE_ERRORS: tuple = (_Image.UnidentifiedImageError, _Image.DecompressionBombError)
except AttributeError:  # pragma: no cover
    _IMAGE_ERRORS = ()

PREVIEW_PX = 320


class UserError(ValueError):
    """Bad input from the extension; the message is shown to the user."""


def ping(_params: dict) -> dict:
    return {
        "pong": True,
        "engine_version": __version__,
        "python": platform.python_version(),
        "platform": sys.platform,
    }


def capabilities(_params: dict) -> dict:
    """What this engine build can do. Grows with each milestone."""
    return {
        "engine_version": __version__,
        "operations": list(imaging.OPERATIONS),
        "formats": list(imaging.OUTPUT_FORMATS),
        "library": True,
        "pbr_maps": list(pbr.MAP_KINDS),
        "providers": registry.available(),
        "local_ai": local_ai.status(),
    }


# ------------------------------------------------------------------ images


def _source(params: dict) -> str:
    src = params.get("src")
    if not src or not os.path.isfile(src):
        raise UserError(f"Image not found: {src}")
    return src


def _max_px(params: dict) -> int:
    return int(imaging._clamp(params.get("max_px", imaging.DEFAULT_MAX_PX), 64, 16384))


def image_info(params: dict) -> dict:
    img = imaging.open_image(_source(params))
    return {"width": img.width, "height": img.height, "alpha": img.mode == "RGBA"}


def image_process(params: dict, job: Job = NO_JOB) -> dict:
    """Applies the steps to a full-size image and writes a new file.

    The source file is never changed.
    """
    src = _source(params)
    out_dir = params.get("out_dir")
    if not out_dir:
        raise UserError("No output folder given")
    os.makedirs(out_dir, exist_ok=True)
    started = time.monotonic()
    img = imaging.open_image(src)
    ctx = imaging.Context(max_px=_max_px(params), job=job)
    # With an explicit format and no steps, the image is only converted.
    convert_only = str(params.get("format") or "auto").lower() != "auto"
    img = imaging.apply_steps(img, params.get("steps"), ctx, allow_empty=convert_only)
    fmt = imaging.choose_format(params.get("format"), src, img)
    stem = (
        re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(params.get("name") or "texture")).strip()
        or "texture"
    )
    path = os.path.join(out_dir, f"{stem[:60]}-{uuid.uuid4().hex[:8]}.{fmt}")
    job.progress(0.9, "saving")
    imaging.save_image(img, path, fmt, int(params.get("quality", 90)))
    return {
        "path": path,
        "width": img.width,
        "height": img.height,
        "format": fmt,
        "bytes": os.path.getsize(path),
        "limited": ctx.limited,
        "seconds": round(time.monotonic() - started, 2),
        "notes": ctx.notes,
        "ai": ctx.ai_used or None,
        "world_scale": [round(v, 6) for v in ctx.world_scale],
    }


def image_preview(params: dict) -> dict:
    """Before/after preview on a small copy; also reports the final size."""
    src = _source(params)
    small, full_size = imaging.open_preview(src, int(params.get("size", PREVIEW_PX)))
    ctx = imaging.Context(max_px=_max_px(params), preview=True, logical_size=full_size)
    after = imaging.apply_steps(small.copy(), params.get("steps"), ctx, allow_empty=True)
    return {
        "before": imaging.data_url(small),
        "after": imaging.data_url(after),
        "source_size": list(full_size),
        "result_size": list(ctx.logical_size),
        "limited": ctx.limited,
    }


# ------------------------------------------------------------------ PBR


def _map_kinds(params: dict) -> tuple:
    kinds = tuple(k for k in (params.get("maps") or pbr.MAP_KINDS) if k in pbr.MAP_KINDS)
    if not kinds:
        raise UserError("Choose at least one map")
    return kinds


def pbr_preview(params: dict) -> dict:
    """Small versions of the maps plus a lit preview of the result."""
    small, _full = imaging.open_preview(_source(params), int(params.get("size", PREVIEW_PX)))
    maps = pbr.generate(small, params.get("params"), _map_kinds(params) + ("normal", "ao"))
    wanted = _map_kinds(params)
    return {
        "maps": {k: imaging.data_url(v) for k, v in maps.items() if k in wanted},
        "shaded": imaging.data_url(pbr.shaded_preview(small, maps)),
        "color": imaging.data_url(small),
    }


def pbr_generate(params: dict, job: Job = NO_JOB) -> dict:
    """Writes the maps as PNG files next to each other in out_dir."""
    src = _source(params)
    out_dir = params.get("out_dir")
    if not out_dir:
        raise UserError("No output folder given")
    os.makedirs(out_dir, exist_ok=True)
    img = imaging.open_image(src)
    img = imaging.fit_within(img, _max_px(params))
    maps = pbr.generate(img, params.get("params"), _map_kinds(params), job)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(params.get("name") or "texture")).strip()
    tag = uuid.uuid4().hex[:8]
    paths = {}
    for index, (kind, map_img) in enumerate(maps.items()):
        job.progress(0.85 + 0.15 * index / len(maps), f"saving {kind}")
        path = os.path.join(out_dir, f"{(stem or 'texture')[:60]}-{tag}_{kind}.png")
        map_img.save(path, "PNG", compress_level=1)  # maps: speed over a few % size
        paths[kind] = path
    return {"maps": paths, "width": img.width, "height": img.height}


# --------------------------------------------------------------- generators

GENERATOR_PREVIEW_PX = 384


def _from_image(params: dict, size: int, preview: bool) -> generators.Result:
    """kind "image": the user's own picture as the material's texture."""
    src = _source(params)
    if preview:
        img, _full = imaging.open_preview(src, size)
    else:
        img = imaging.fit_within(imaging.open_image(src), size)
    width_mm = float((params.get("params") or {}).get("width_mm") or 1000)
    return generators.Result(img.convert("RGB"), None, None, width_mm)


def _generated(params: dict, size: int, job: Job = NO_JOB, preview: bool = False):
    if params.get("kind") == "image":
        result = _from_image(params, size, preview)
    else:
        result = generators.generate(params.get("kind"), params.get("params"), size, job)
    pbr_params = {"normal_strength": 3, "ao_strength": 0.5, **(params.get("pbr") or {})}
    maps = pbr.generate(
        result.color,
        pbr_params,
        ("normal", "roughness", "ao", "height"),
        job,
        height=result.height,
        roughness=result.roughness,
    )
    return result, maps


def generate_preview(params: dict) -> dict:
    """A generated material at preview size: colour, maps and a lit view."""
    result, maps = _generated(params, int(params.get("size", GENERATOR_PREVIEW_PX)), preview=True)
    return {
        "color": imaging.data_url(result.color),
        "maps": {k: imaging.data_url(v) for k, v in maps.items()},
        "shaded": imaging.data_url(pbr.shaded_preview(result.color, maps)),
        "width_mm": result.width_mm,
        "kinds": sorted(generators.GENERATORS),
    }


def _average_hex(img) -> str:
    r, g, b = (
        int(v)
        for v in img.convert("RGB").resize((1, 1), imaging.Image.Resampling.BOX).getpixel((0, 0))
    )
    return f"#{r:02x}{g:02x}{b:02x}"


def generate_create(params: dict, job: Job = NO_JOB) -> dict:
    """Writes a generated material (colour + maps) and returns it as a
    library-style item that the extension can add to the model or library."""
    out_dir = params.get("out_dir")
    if not out_dir:
        raise UserError("No output folder given")
    os.makedirs(out_dir, exist_ok=True)
    size = int(
        imaging._clamp(params.get("size", 2048), 256, min(_max_px(params), generators.MAX_SIZE))
    )
    job.progress(0.05, "generating")
    result, maps = _generated(params, size, job)
    stem = re.sub(
        r'[<>:"/\\|?*\x00-\x1f]', "_", str(params.get("name") or params.get("kind") or "material")
    )
    stem = (stem.strip() or "material")[:60]
    tag = uuid.uuid4().hex[:8]
    job.progress(0.85, "saving")
    texture = os.path.join(out_dir, f"{stem}-{tag}.png")
    result.color.save(texture, "PNG", compress_level=3)
    wanted = params.get("maps") or ["normal", "roughness", "ao"]
    paths = {}
    for kind in ("normal", "roughness", "ao", "height"):
        if kind in wanted and kind in maps:
            path = os.path.join(out_dir, f"{stem}-{tag}_{kind}.png")
            maps[kind].save(path, "PNG", compress_level=1)
            paths[kind] = path
    return {
        "name": str(params.get("name") or stem),
        "texture": texture,
        "maps": paths,
        "width_mm": float(params.get("width_mm") or result.width_mm),
        "color": _average_hex(result.color),
        "pbr": {"roughness_factor": 1.0, "metallic_factor": float(result.metallic)},
        "px": [result.color.width, result.color.height],
    }


# ------------------------------------------------------------------ library


def _library(params: dict) -> Library:
    return Library(params.get("root") or "")


def library_list(params: dict) -> dict:
    lib = _library(params)
    items = lib.list(
        params.get("query", ""),
        params.get("category", ""),
        bool(params.get("favorites")),
        params.get("sort", "name"),
    )
    return {"items": items, "categories": lib.categories(), "total": lib.count()}


def library_get(params: dict) -> dict:
    return _library(params).get(params.get("id"))


def library_add(params: dict) -> dict:
    return _library(params).add(params.get("item") or {})


def library_update(params: dict) -> dict:
    return _library(params).update(params.get("id"), params.get("changes") or {})


def library_delete(params: dict) -> dict:
    _library(params).delete(params.get("id"))
    return {"ok": True}


def library_import_folder(params: dict, job: Job = NO_JOB) -> dict:
    return _library(params).import_folder(
        params.get("folder"),
        params.get("category", ""),
        params.get("tags"),
        params.get("width_mm", 1000.0),
        bool(params.get("recursive")),
        job=job,
    )


# ------------------------------------------------------------------ local AI


def ai_test(params: dict, job: Job = NO_JOB) -> dict:
    """Loads the AI model and upscales a small test image; reports the speed."""
    import numpy as np  # noqa: PLC0415

    device = str(params.get("device") or "auto")
    started = time.monotonic()
    try:
        local_ai.session(device)
        loaded = time.monotonic()
        sample = (np.random.default_rng(1).random((128, 128, 3)) * 255).astype("uint8")
        local_ai.upscale4x(sample, device=device, job=job, tile=128)
    except local_ai.LocalAIUnavailable as exc:
        return {**local_ai.status(), "ok": False, "reason": str(exc)}
    done = time.monotonic()
    return {
        **local_ai.status(),
        "ok": True,
        "load_seconds": round(loaded - started, 2),
        "tile_seconds": round(done - loaded, 3),
    }


def ai_compare(params: dict, job: Job = NO_JOB) -> dict:
    """Basic vs Local AI on a small crop of the texture, both 4x, for the panel."""
    src = _source(params)
    side = int(imaging._clamp(params.get("crop", 128), 32, 256))
    img = imaging.open_image(src).convert("RGB")
    cx, cy = img.width // 2, img.height // 2
    crop = img.crop((cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2))
    size = (crop.width * 4, crop.height * 4)
    basic = imaging.upscale(
        crop, {"factor": 4, "quality": "basic"}, imaging.Context(logical_size=crop.size)
    )
    ctx = imaging.Context(logical_size=crop.size, job=job)
    ai = imaging.upscale(crop, {"factor": 4, "quality": "ai", "tileable": False}, ctx)
    return {
        "basic": imaging.data_url(basic),
        "ai": imaging.data_url(ai),
        "size": list(size),
        "device": ctx.ai_used or None,
        "notes": ctx.notes,
    }


METHODS = {
    "ping": ping,
    "capabilities": capabilities,
    "ai.test": ai_test,
    "generate.preview": generate_preview,
    "generate.create": generate_create,
    "ai.compare": ai_compare,
    "image.info": image_info,
    "image.process": image_process,
    "image.preview": image_preview,
    "pbr.preview": pbr_preview,
    "pbr.generate": pbr_generate,
    "library.list": library_list,
    "library.get": library_get,
    "library.add": library_add,
    "library.update": library_update,
    "library.delete": library_delete,
    "library.import_folder": library_import_folder,
}

# Methods that run on a worker thread with progress and cancel; they take
# (params, job).
JOB_METHODS = {
    "image.process",
    "library.import_folder",
    "pbr.generate",
    "ai.test",
    "ai.compare",
    "generate.create",
}

# Errors whose message is meant for the user (no stack trace in the log).
USER_ERRORS = (
    UserError,
    LibraryError,
    imaging.StepError,
    generators.GeneratorError,
    *_IMAGE_ERRORS,
)
