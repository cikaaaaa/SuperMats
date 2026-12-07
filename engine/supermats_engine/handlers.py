"""RPC methods exposed to the SketchUp extension."""

from __future__ import annotations

import os
import platform
import re
import sys
import time
import uuid

from . import __version__
from .library import Library, LibraryError
from .ops import imaging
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
        "providers": registry.available(),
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


def image_process(params: dict) -> dict:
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
    ctx = imaging.Context(max_px=_max_px(params))
    # With an explicit format and no steps, the image is only converted.
    convert_only = str(params.get("format") or "auto").lower() != "auto"
    img = imaging.apply_steps(img, params.get("steps"), ctx, allow_empty=convert_only)
    fmt = imaging.choose_format(params.get("format"), src, img)
    stem = (
        re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(params.get("name") or "texture")).strip()
        or "texture"
    )
    path = os.path.join(out_dir, f"{stem[:60]}-{uuid.uuid4().hex[:8]}.{fmt}")
    imaging.save_image(img, path, fmt, int(params.get("quality", 90)))
    return {
        "path": path,
        "width": img.width,
        "height": img.height,
        "format": fmt,
        "bytes": os.path.getsize(path),
        "limited": ctx.limited,
        "seconds": round(time.monotonic() - started, 2),
    }


def image_preview(params: dict) -> dict:
    """Before/after preview on a small copy; also reports the final size."""
    src = _source(params)
    full = imaging.open_image(src)
    small = imaging.fit_within(full, int(params.get("size", PREVIEW_PX)))
    ctx = imaging.Context(max_px=_max_px(params), preview=True, logical_size=full.size)
    after = imaging.apply_steps(small.copy(), params.get("steps"), ctx, allow_empty=True)
    return {
        "before": imaging.data_url(small),
        "after": imaging.data_url(after),
        "source_size": list(full.size),
        "result_size": list(ctx.logical_size),
        "limited": ctx.limited,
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


def library_import_folder(params: dict) -> dict:
    return _library(params).import_folder(
        params.get("folder"),
        params.get("category", ""),
        params.get("tags"),
        params.get("width_mm", 1000.0),
        bool(params.get("recursive")),
    )


METHODS = {
    "ping": ping,
    "capabilities": capabilities,
    "image.info": image_info,
    "image.process": image_process,
    "image.preview": image_preview,
    "library.list": library_list,
    "library.get": library_get,
    "library.add": library_add,
    "library.update": library_update,
    "library.delete": library_delete,
    "library.import_folder": library_import_folder,
}

# Errors whose message is meant for the user (no stack trace in the log).
USER_ERRORS = (UserError, LibraryError, imaging.StepError, *_IMAGE_ERRORS)
