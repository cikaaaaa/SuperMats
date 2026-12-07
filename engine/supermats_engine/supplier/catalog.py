"""Catalogue pages and screenshots: swatches with their printed labels."""

from __future__ import annotations

import logging

import numpy as np
from PIL import Image

from . import details, ocr
from .regions import Box, find_swatches

log = logging.getLogger("supermats.supplier")

LABEL_REACH = 0.6  # how far below a swatch its label may start, in swatch heights


def _labels(box: Box, lines: list[ocr.TextLine], boxes: list[Box]) -> list[str]:
    """Text printed just under the swatch, left-aligned with it."""
    reach = box.y1 + max(24, int(LABEL_REACH * box.height))
    below = [
        b.y0 for b in boxes if b is not box and b.y0 > box.y1 and b.x0 < box.x1 and b.x1 > box.x0
    ]
    if below:
        reach = min(reach, min(below))
    picked = []
    for line in lines:
        if line.y0 < box.y1 - 4 or line.y0 > reach:
            continue
        if line.x0 < box.x0 - 8 or line.x0 > box.x0 + 0.6 * box.width:
            continue
        picked.append(line)
    picked.sort(key=lambda t: (t.y0, t.x0))
    return [t.text for t in picked[:3]]


def _category(lines: list[ocr.TextLine], boxes: list[Box]) -> str | None:
    """The page heading (e.g. 'WOODGRAIN · CLASSICAL'), above the first swatch."""
    top = min((b.y0 for b in boxes), default=None)
    for line in lines:
        if top is not None and line.y1 > top:
            break
        if len(line.text) >= 4 and not details.is_code(line.text) and not line.text.isdigit():
            return details.tidy_name(line.text.replace("·", " · ").replace("  ", " "))
    return None


def scan(
    image: Image.Image, text: list[ocr.TextLine] | None = None, read_labels: bool = True
) -> dict:
    """Swatches on a catalogue page or screenshot, with code and name where printed.

    ``text`` is the page's own text (from a PDF); without it the labels are
    read from the picture when the text reader is available.
    """
    rgb = np.asarray(image.convert("RGB"))
    boxes = find_swatches(rgb)
    lines = text or []
    note = None
    if not lines and read_labels and boxes:
        try:
            lines = ocr.read_text(rgb)
        except (ocr.OCRUnavailable, Exception) as exc:  # noqa: BLE001 - labels are optional
            log.warning("labels not read: %s", exc)
            note = "Names could not be read automatically; type them in."
    swatches = []
    for box in boxes:
        label = details.label_from_lines(_labels(box, lines, boxes))
        swatches.append(
            {
                "box": box.as_list(),
                "code": label["code"],
                "name": label["name"],
                "title": details.title_for(label["code"], label["name"]),
            }
        )
    return {
        "width": image.width,
        "height": image.height,
        "swatches": swatches,
        "category": _category(lines, boxes),
        "note": note,
    }


def crop(image: Image.Image, box, corners=None) -> Image.Image:
    """The swatch picture: a rectangle [x, y, w, h], or four corners for a
    photo taken at an angle (top-left, top-right, bottom-right, bottom-left)."""
    if corners:
        return straighten(image, corners)
    x, y, w, h = (int(round(float(v))) for v in box)
    x = max(0, min(x, image.width - 1))
    y = max(0, min(y, image.height - 1))
    w = max(1, min(w, image.width - x))
    h = max(1, min(h, image.height - y))
    return image.crop((x, y, x + w, y + h))


def straighten(image: Image.Image, corners) -> Image.Image:
    """Perspective correction: the four corners become a flat rectangle."""
    pts = np.asarray(corners, dtype=np.float64).reshape(4, 2)
    tl, tr, br, bl = pts
    width = int(round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))))
    height = int(round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))))
    if width < 8 or height < 8:
        raise ValueError("The corners are too close together")
    dst = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float64)
    # Solve for the transform that maps output pixels back to the source.
    rows = []
    rhs = []
    for (u, v), (x, y) in zip(dst, pts, strict=True):
        rows.append([u, v, 1, 0, 0, 0, -u * x, -v * x])
        rows.append([0, 0, 0, u, v, 1, -u * y, -v * y])
        rhs += [x, y]
    coeffs = np.linalg.solve(np.asarray(rows), np.asarray(rhs))
    return image.transform(
        (width, height), Image.Transform.PERSPECTIVE, tuple(coeffs), Image.BICUBIC
    )
