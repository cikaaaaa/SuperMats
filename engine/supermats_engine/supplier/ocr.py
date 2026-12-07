"""Reading printed labels (code and name) from catalogue pictures.

Uses the PP-OCRv3 text detector and recogniser from PaddleOCR (Apache-2.0,
see models/README.md), run by ONNX Runtime on the processor. The small
pre- and post-processing that PaddleOCR does with OpenCV is done here with
numpy, so the engine needs no extra libraries.

Catalogue labels are printed horizontally, so text boxes are kept as plain
rectangles.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image

from ..ai import local as local_ai
from .regions import _box_mean, components

log = logging.getLogger("supermats.ocr")

DET_MODEL = "ppocr-v3-det.onnx"
REC_MODEL = "ppocr-v3-rec.onnx"
DET_MIN_SIDE = 736  # PaddleOCR's default: smaller pages are enlarged
DET_MAX_SIDE = 2400
DET_THRESH = 0.3
BOX_THRESH = 0.5
UNCLIP = 1.6
REC_HEIGHT = 48
MIN_SCORE = 0.5

_lock = threading.Lock()
_sessions: dict = {}


class OCRUnavailable(RuntimeError):
    """The text reader cannot run here; labels are left for the user to type."""


@dataclass
class TextLine:
    x0: int
    y0: int
    x1: int
    y1: int
    text: str
    score: float

    def as_dict(self) -> dict:
        return {"box": [self.x0, self.y0, self.x1 - self.x0, self.y1 - self.y0], "text": self.text}


def _session(name: str):
    with _lock:
        if name not in _sessions:
            ort = local_ai._ort()
            path = local_ai.model_dir() / name
            if not path.is_file():
                raise OCRUnavailable(f"Text reading model missing: {name}")
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            try:
                _sessions[name] = ort.InferenceSession(
                    str(path), opts, providers=["CPUExecutionProvider"]
                )
            except Exception as exc:  # noqa: BLE001 - corrupt file or runtime problem
                raise OCRUnavailable(f"Text reading could not start: {exc}") from exc
        return _sessions[name]


def available() -> bool:
    try:
        local_ai._ort()
    except local_ai.LocalAIUnavailable:
        return False
    return all((local_ai.model_dir() / m).is_file() for m in (DET_MODEL, REC_MODEL))


_charset: tuple[list[str], np.ndarray] | None = None


def _characters() -> tuple[list[str], np.ndarray]:
    """The recogniser's characters, and which of them may be read.

    The model knows thousands of Chinese characters too; catalogue codes and
    names here are Latin, so only printable ASCII (plus the CTC blank) is
    allowed, which stops 'E3' being read as a Chinese word.
    """
    global _charset
    if _charset is None:
        meta = _session(REC_MODEL).get_modelmeta().custom_metadata_map
        chars = ["", *meta.get("character", "").splitlines(), " "]  # index 0: CTC blank
        allowed = np.array(
            [i == 0 or (len(c) == 1 and 32 <= ord(c) < 127) for i, c in enumerate(chars)]
        )
        _charset = (chars, allowed)
    return _charset


def _bgr_norm(arr: np.ndarray, mean, std) -> np.ndarray:
    bgr = arr[..., ::-1].astype(np.float32) / 255.0
    return ((bgr - np.asarray(mean, np.float32)) / np.asarray(std, np.float32)).transpose(2, 0, 1)


def _detect(rgb: np.ndarray) -> list[tuple[int, int, int, int]]:
    h, w = rgb.shape[:2]
    scale = max(1.0, DET_MIN_SIDE / min(h, w))
    scale = min(scale, DET_MAX_SIDE / max(h, w))
    nh = max(32, int(round(h * scale / 32)) * 32)
    nw = max(32, int(round(w * scale / 32)) * 32)
    img = np.asarray(Image.fromarray(rgb).resize((nw, nh), Image.BICUBIC))
    x = _bgr_norm(img, (0.485, 0.456, 0.406), (0.229, 0.224, 0.225))[None]
    sess = _session(DET_MODEL)
    prob = sess.run(None, {sess.get_inputs()[0].name: x})[0][0, 0]
    mask = prob > DET_THRESH
    mask[:-1, :-1] |= mask[1:, 1:]  # PaddleOCR's 2x2 dilation
    sy, sx = h / nh, w / nw
    boxes = []
    for x0, y0, x1, y1, _n in components(mask):
        bw, bh = x1 - x0, y1 - y0
        if min(bw, bh) < 3:
            continue
        if prob[y0:y1, x0:x1].mean() < BOX_THRESH:
            continue
        grow = bw * bh * UNCLIP / (2 * (bw + bh))  # PaddleOCR's "unclip" distance
        boxes.append(
            (
                max(0, int((x0 - grow) * sx)),
                max(0, int((y0 - grow) * sy)),
                min(w, int(np.ceil((x1 + grow) * sx))),
                min(h, int(np.ceil((y1 + grow) * sy))),
            )
        )
    return boxes


def _recognise(rgb: np.ndarray, boxes) -> list[tuple[str, float]]:
    if not boxes:
        return []
    crops = []
    for x0, y0, x1, y1 in boxes:
        crop = Image.fromarray(rgb[y0:y1, x0:x1])
        width = max(8, int(np.ceil(REC_HEIGHT * crop.width / max(1, crop.height))))
        crops.append(np.asarray(crop.resize((width, REC_HEIGHT), Image.BICUBIC)))
    sess = _session(REC_MODEL)
    chars, allowed = _characters()
    results = []
    for crop in crops:  # one at a time: labels differ a lot in width
        x = ((crop[..., ::-1].astype(np.float32) / 255.0 - 0.5) / 0.5).transpose(2, 0, 1)[None]
        probs = sess.run(None, {sess.get_inputs()[0].name: x})[0][0]
        if probs.shape[1] == len(allowed):
            probs = np.where(allowed, probs, 0.0)
        best = probs.argmax(axis=1)
        keep = np.ones(len(best), bool)
        keep[1:] = best[1:] != best[:-1]
        keep &= best != 0
        idx = best[keep]
        text = "".join(chars[i] if i < len(chars) else "" for i in idx)
        score = float(probs.max(axis=1)[keep].mean()) if keep.any() else 0.0
        results.append((text.strip(), score))
    return results


def read_text(rgb: np.ndarray) -> list[TextLine]:
    """All printed text lines in the picture, top to bottom."""
    rgb = np.ascontiguousarray(rgb[..., :3])
    boxes = _detect(rgb)
    lines = []
    for box, (text, score) in zip(boxes, _recognise(rgb, boxes), strict=True):
        if text and score >= MIN_SCORE:
            lines.append(TextLine(*box, text=text, score=round(score, 3)))
    lines.sort(key=lambda t: (t.y0, t.x0))
    return lines


__all__ = ["OCRUnavailable", "TextLine", "available", "read_text", "_box_mean"]
