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
from .ops import generators, grout, imaging, pbr
from .providers import registry
from .supplier import SupplierError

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
        "supplier": True,
        "grout_patterns": list(grout.PATTERNS),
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


# ------------------------------------------------------------------ supplier

SUPPLIER_PREVIEW_PX = 360
PAGE_PREVIEW_PX = 1400
SMALL_SWATCH_PX = 1024  # smaller pictures are offered Local AI 4x


def _out_dir(params: dict) -> str:
    out_dir = params.get("out_dir")
    if not out_dir:
        raise UserError("No output folder given")
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


def _thumb_url(img, size: int) -> str:
    img = img.copy()
    img.thumbnail((size, size))
    return imaging.data_url(img)


def supplier_web(params: dict, job: Job = NO_JOB) -> dict:
    """A supplier page: its products (list page) or its pictures and details."""
    from .supplier import web  # noqa: PLC0415

    page = web.read_page(str(params.get("url") or ""), _out_dir(params), job)
    if page["kind"] == "list":
        thumbs = web.thumbnails([p["thumb"] for p in page["products"]], page["url"], job=job)
        for product, thumb in zip(page["products"], thumbs, strict=True):
            product["preview"] = imaging.data_url(thumb) if thumb else None
        return page
    for pic in page["pictures"]:
        pic["preview"] = _thumb_url(imaging.open_image(pic["path"]), SUPPLIER_PREVIEW_PX)
    return page


def supplier_web_many(params: dict, job: Job = NO_JOB) -> dict:
    """The product pages picked on a list page, with each one's best picture."""
    from .supplier import web  # noqa: PLC0415

    links = [str(u) for u in (params.get("links") or [])][:60]
    if not links:
        raise UserError("Tick at least one product")
    pages = web.read_products(links, _out_dir(params), job)
    for page in pages:
        for pic in page.get("pictures", [])[1:]:  # only the best one is kept
            _remove(pic["path"])
        if page.get("pictures"):
            best = page["pictures"][0]
            best["preview"] = _thumb_url(imaging.open_image(best["path"]), SUPPLIER_PREVIEW_PX)
            page["pictures"] = [best]
    return {"products": pages}


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def supplier_pdf(params: dict, job: Job = NO_JOB) -> dict:
    """Page count and a small picture of each page of a PDF catalogue."""
    from .supplier import pdf  # noqa: PLC0415

    src = _source(params)
    thumbs = pdf.thumbnails(src, job)
    return {"pages": len(thumbs), "thumbs": [imaging.data_url(t) for t in thumbs]}


def supplier_scan(params: dict, job: Job = NO_JOB) -> dict:
    """Swatches on one PDF page or on a picture (screenshot, scan, photo).

    A PDF page is saved as a picture in out_dir ("page_src"), which the
    extension then passes to supplier.extract.
    """
    from .supplier import catalog, pdf  # noqa: PLC0415

    src = _source(params)
    job.progress(0.1, "reading the page")
    if src.lower().endswith(".pdf"):
        page = pdf.render_page(src, int(params.get("page", 0)))
        image, text = page.image, page.text
        page_src = os.path.join(_out_dir(params), f"page-{uuid.uuid4().hex[:8]}.png")
        image.save(page_src, "PNG", compress_level=1)
    else:
        image, text, page_src = imaging.open_image(src).convert("RGB"), None, src
    job.progress(0.4, "finding swatches")
    found = catalog.scan(image, text)
    preview = image.copy()
    preview.thumbnail((PAGE_PREVIEW_PX, PAGE_PREVIEW_PX))
    return {
        **found,
        "page_src": page_src,
        "preview": imaging.data_url(preview),
        "preview_scale": preview.width / image.width,
    }


def supplier_extract(params: dict, job: Job = NO_JOB) -> dict:
    """Cuts one swatch out (optionally straightened), enlarges small ones with
    Local AI if asked, and writes it as a PNG for the new material."""
    from .supplier import catalog  # noqa: PLC0415

    src = _source(params)
    image = imaging.open_image(src).convert("RGB")
    try:
        picture = catalog.crop(
            image, params.get("box") or [0, 0, image.width, image.height], params.get("corners")
        )
    except ValueError as exc:
        raise UserError(str(exc)) from exc
    ctx = imaging.Context(max_px=_max_px(params), job=job, logical_size=picture.size)
    enlarge = str(params.get("enlarge") or "none")
    if enlarge in ("ai", "basic") and max(picture.size) < SMALL_SWATCH_PX:
        quality = "auto" if enlarge == "ai" else "basic"
        picture = imaging.upscale(
            picture, {"factor": 4, "quality": quality, "tileable": False}, ctx
        )
    path = os.path.join(_out_dir(params), f"swatch-{uuid.uuid4().hex[:8]}.png")
    job.progress(0.95, "saving")
    picture.save(path, "PNG")
    return {
        "path": path,
        "width": picture.width,
        "height": picture.height,
        "preview": _thumb_url(picture, SUPPLIER_PREVIEW_PX),
        "ai": ctx.ai_used or None,
        "notes": ctx.notes,
    }


def supplier_test(_params: dict, job: Job = NO_JOB) -> dict:
    """Self-check for the packaged engine: a made-up catalogue page saved as
    a PDF, rendered with pdfium and scanned, with its labels read."""
    import tempfile  # noqa: PLC0415

    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    from .supplier import catalog, ocr, pdf  # noqa: PLC0415

    page = Image.new("RGB", (600, 400), (16, 19, 24))
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=14)
    for i in range(3):
        page.paste((60 + 60 * i, 120, 80), (40 + 180 * i, 60, 190 + 180 * i, 200))
        draw.text((40 + 180 * i, 208), f"AB-12{i}{i}", fill=(220, 220, 220), font=font)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "test.pdf")
        page.save(path, "PDF", resolution=72)
        job.progress(0.3, "PDF")
        image = pdf.render_page(path, 0).image
    found = catalog.scan(image)
    codes = [s["code"] for s in found["swatches"]]
    read = sum(1 for i, c in enumerate(codes) if c == f"AB-12{i}{i}")
    return {
        "ok": len(codes) == 3 and read >= 2,
        "swatches": len(codes),
        "codes": codes,
        "ocr": ocr.available(),
        "note": found["note"],
    }


# ------------------------------------------------------------------ grout

GROUT_PREVIEW_PX = 640
_grout_cache: dict = {}


def _grout_source(params: dict):
    """The material's texture, its clean tiles (when grout is removed) and
    what was found, cached per file and manual grid for the live preview."""
    src = _source(params)
    p = params.get("params") or {}
    manual = p.get("manual") or {}
    cols, rows = int(manual.get("cols") or 0), int(manual.get("rows") or 0)
    key = (src, os.path.getmtime(src), cols, rows)
    if key not in _grout_cache:
        img = imaging.open_image(src).convert("RGB")
        grid = grout.detect(img, cols or None, rows or None)
        if len(_grout_cache) > 8:
            _grout_cache.clear()
        _grout_cache[key] = (img, grid, grout.clean_tiles(img, grid) if grid.found else [])
    return _grout_cache[key]


def grout_detect(params: dict) -> dict:
    """Existing grout in a texture: where the joints are and the clean tiles."""
    img, grid, _tiles = _grout_source(params)
    return {
        **grid.as_dict(),
        "width": img.width,
        "height": img.height,
        "overlay": imaging.data_url(grout.overlay(img, grid)),
    }


def _grout_build(params: dict, max_px: int, job: Job = NO_JOB) -> grout.Result:
    img, _grid, tiles = _grout_source(params)
    p = params.get("params") or {}
    width_mm = float(params.get("width_mm") or 1000)
    use_tiles = tiles if p.get("remove_grout") and tiles else None
    try:
        return grout.build(img, width_mm, p, tiles=use_tiles, max_px=max_px, job=job)
    except grout.GroutError as exc:
        raise UserError(str(exc)) from exc


def grout_preview(params: dict) -> dict:
    """A small version of the tiled material with its maps, for the 3D view."""
    result = _grout_build(params, GROUT_PREVIEW_PX)
    maps = pbr.generate(
        result.color,
        {"normal_strength": 4, "ao_strength": 0.6},
        ("normal", "roughness", "ao"),
        height=result.height,
        roughness=result.roughness,
    )
    return {
        "color": imaging.data_url(result.color),
        "maps": {k: imaging.data_url(v) for k, v in maps.items()},
        "width_mm": round(result.width_mm, 2),
        "height_mm": round(result.height_mm, 2),
        "tiles": result.tiles,
        "notes": result.notes,
        # Tile outlines in mm within one repeat (x right, y down), for drawing
        # the setting-out lines in SketchUp.
        "cells": [[[round(x, 2), round(y, 2)] for x, y in cell] for cell in result.cells],
    }


def grout_create(params: dict, job: Job = NO_JOB) -> dict:
    """The tiled material at full size: colour, PBR maps and, if asked, the
    joints alone as a transparent PNG."""
    out_dir = params.get("out_dir")
    if not out_dir:
        raise UserError("No output folder given")
    os.makedirs(out_dir, exist_ok=True)
    result = _grout_build(params, int(imaging._clamp(params.get("max_px", 4096), 256, 8192)), job)
    job.progress(0.75, "PBR maps")
    wanted = params.get("maps") or ("normal", "roughness", "ao")
    kinds = tuple(k for k in wanted if k in pbr.MAP_KINDS)
    maps = pbr.generate(
        result.color,
        {"normal_strength": 4, "ao_strength": 0.6},
        kinds,
        height=result.height,
        roughness=result.roughness,
    )
    name = str(params.get("name") or "grout")
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()[:60] or "grout"
    tag = uuid.uuid4().hex[:8]
    texture = os.path.join(out_dir, f"{stem}-{tag}.png")
    job.progress(0.9, "saving")
    result.color.save(texture, "PNG", compress_level=3)
    paths = {}
    for kind, img in maps.items():
        paths[kind] = os.path.join(out_dir, f"{stem}-{tag}_{kind}.png")
        img.save(paths[kind], "PNG", compress_level=1)
    grout_file = None
    if params.get("grout_png"):
        grout_file = os.path.join(out_dir, f"{stem}-{tag}_grout.png")
        joint_color = (params.get("params") or {}).get("grout_color")
        grout.grout_png(result, joint_color).save(grout_file, "PNG")
    return {
        "texture": texture,
        "maps": paths,
        "grout_png": grout_file,
        "width_mm": round(result.width_mm, 3),
        "height_mm": round(result.height_mm, 3),
        "px": [result.color.width, result.color.height],
        "tiles": result.tiles,
        "notes": result.notes,
        # Tile outlines in mm within one repeat (x right, y down), for drawing
        # the setting-out lines in SketchUp.
        "cells": [[[round(x, 2), round(y, 2)] for x, y in cell] for cell in result.cells],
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
    "supplier.web": supplier_web,
    "supplier.web_many": supplier_web_many,
    "supplier.pdf": supplier_pdf,
    "supplier.scan": supplier_scan,
    "supplier.extract": supplier_extract,
    "supplier.test": supplier_test,
    "grout.detect": grout_detect,
    "grout.preview": grout_preview,
    "grout.create": grout_create,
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
    "supplier.web",
    "supplier.web_many",
    "supplier.pdf",
    "supplier.scan",
    "supplier.extract",
    "supplier.test",
    "grout.create",
}

# Errors whose message is meant for the user (no stack trace in the log).
USER_ERRORS = (
    UserError,
    LibraryError,
    imaging.StepError,
    generators.GeneratorError,
    SupplierError,
    grout.GroutError,
    *_IMAGE_ERRORS,
)
