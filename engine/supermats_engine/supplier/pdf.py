"""PDF catalogues: page pictures, printed text and swatch pictures.

Uses pdfium through pypdfium2 (Apache-2.0 / BSD-3-Clause). Pages are
rendered as pictures; for scanned or flattened catalogues (each page one
JPEG) the page is rendered at the picture's own resolution, so nothing is
blurred or invented. The printed text, when the PDF has any, is read
directly; otherwise the labels are read from the picture (see ocr.py).
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image

from . import SupplierError
from .ocr import TextLine

VECTOR_SCALE = 3.0  # 216 dpi for pages drawn as text and shapes
MAX_SCALE = 6.0
MAX_PAGE_PX = 6000  # longer side of a rendered page
THUMB_PX = 160

_lock = threading.Lock()  # pdfium is not thread-safe


def _pdfium():
    try:
        import pypdfium2  # noqa: PLC0415 - imported on first use
    except Exception as exc:  # noqa: BLE001
        raise SupplierError(f"PDF support is not installed ({exc.__class__.__name__})") from exc
    return pypdfium2


@dataclass
class Page:
    image: Image.Image  # RGB
    scale: float  # pixels per PDF point
    text: list[TextLine]  # the PDF's own text, in pixels; empty for picture-only pages


def _open(path: str):
    if not path or not os.path.isfile(path):
        raise SupplierError(f"File not found: {path}")
    pdfium = _pdfium()
    try:
        return pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        raise SupplierError(f"This PDF could not be opened ({exc})") from exc


def page_count(path: str) -> int:
    with _lock:
        pdf = _open(path)
        try:
            return len(pdf)
        finally:
            pdf.close()


def _page(pdf, index: int):
    if not 0 <= index < len(pdf):
        raise SupplierError(f"The PDF has no page {index + 1}")
    return pdf[index]


def _native_scale(page) -> float:
    """Pixels per point of the largest picture on the page, if it fills most of it."""
    import pypdfium2.raw as raw  # noqa: PLC0415

    pw, ph = page.get_size()
    best = 0.0
    for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=2):
        x0, y0, x1, y1 = obj.get_bounds()
        if (x1 - x0) * (y1 - y0) < 0.5 * pw * ph:
            continue
        px_w, _px_h = obj.get_px_size()
        best = max(best, px_w / max(1.0, x1 - x0))
    return best


def _text_lines(page, scale: float, height_pt: float) -> list[TextLine]:
    tp = page.get_textpage()
    try:
        lines = []
        for i in range(tp.count_rects()):
            left, bottom, right, top = tp.get_rect(i)
            text = tp.get_text_bounded(left, bottom, right, top).strip()
            if text:
                lines.append(
                    TextLine(
                        int(left * scale),
                        int((height_pt - top) * scale),
                        int(np.ceil(right * scale)),
                        int(np.ceil((height_pt - bottom) * scale)),
                        text=" ".join(text.split()),
                        score=1.0,
                    )
                )
        lines.sort(key=lambda t: (t.y0, t.x0))
        return lines
    finally:
        tp.close()


def render_page(path: str, index: int) -> Page:
    with _lock:
        pdf = _open(path)
        try:
            page = _page(pdf, index)
            pw, ph = page.get_size()
            native = _native_scale(page)
            scale = native if native > 0 else VECTOR_SCALE
            scale = min(scale, MAX_SCALE, MAX_PAGE_PX / max(pw, ph))
            image = page.render(scale=scale).to_pil().convert("RGB")
            text = _text_lines(page, scale, ph)
            return Page(image, scale, text)
        finally:
            pdf.close()


def thumbnails(path: str, job=None, size: int = THUMB_PX) -> list[Image.Image]:
    """A small picture of every page, for choosing one."""
    with _lock:
        pdf = _open(path)
        try:
            thumbs = []
            for i in range(len(pdf)):
                if job is not None:
                    job.progress(i / len(pdf), f"page {i + 1}")
                page = pdf[i]
                pw, ph = page.get_size()
                img = page.render(scale=size / max(pw, ph)).to_pil().convert("RGB")
                thumbs.append(img)
            return thumbs
        finally:
            pdf.close()
