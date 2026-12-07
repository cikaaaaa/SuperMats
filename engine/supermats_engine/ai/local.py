"""Local AI upscaling with Real-ESRGAN, run by ONNX Runtime.

The model runs on the graphics card through DirectML on Windows (NVIDIA, AMD
and Intel cards alike) and falls back to the processor when no usable card is
found. Large images are processed in overlapping tiles, so 8K textures fit in
memory and progress can be reported and cancelled between tiles.

ONNX Runtime is imported lazily: the engine starts just as fast as before, and
a build without it simply reports Local AI as unavailable.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..jobs import NO_JOB, Job

log = logging.getLogger("supermats.ai")

MODEL_FILE = "realesr-general-x4v3.onnx"
MODEL_NAME = "Real-ESRGAN general x4 v3"
SCALE = 4
TILE = 256  # input pixels per tile side
PAD = 16  # overlap around each tile, cut away after upscaling (hides tile seams)

GPU_PROVIDERS = ("DmlExecutionProvider", "CUDAExecutionProvider", "CoreMLExecutionProvider")
DEVICES = ("auto", "gpu", "cpu")


class LocalAIUnavailable(RuntimeError):
    """Local AI cannot run here; the caller falls back to Basic."""


def model_dir() -> Path:
    """models/ next to the engine: inside the PyInstaller bundle, or engine/models."""
    override = os.environ.get("SUPERMATS_MODELS")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "models"
    return Path(__file__).resolve().parents[2] / "models"


def _ort():
    try:
        import onnxruntime  # noqa: PLC0415 - optional, heavy, imported on first use
    except Exception as exc:  # ImportError or a broken DLL
        raise LocalAIUnavailable(f"AI runtime not installed ({exc.__class__.__name__})") from exc
    return onnxruntime


@dataclass
class _State:
    session: object | None = None
    device: str = ""  # "gpu" or "cpu" once a session exists
    provider: str = ""
    wanted: str = "auto"
    error: str = ""
    lock: threading.Lock = field(default_factory=threading.Lock)


_state = _State()


def status() -> dict:
    """Cheap description for capabilities: no model is loaded."""
    path = model_dir() / MODEL_FILE
    info = {
        "available": False,
        "model": MODEL_NAME,
        "device": _state.device or None,
        "provider": _state.provider or None,
        "reason": "",
    }
    if not path.is_file():
        info["reason"] = "AI model file missing"
        return info
    try:
        ort = _ort()
    except LocalAIUnavailable as exc:
        info["reason"] = str(exc)
        return info
    providers = ort.get_available_providers()
    info["available"] = True
    info["gpu"] = any(p in providers for p in GPU_PROVIDERS)
    info["runtime"] = getattr(ort, "__version__", "")
    if _state.error:
        info["reason"] = _state.error
    return info


def _providers(ort, wanted: str) -> list:
    available = ort.get_available_providers()
    gpu = [p for p in GPU_PROVIDERS if p in available]
    if wanted == "cpu" or not gpu:
        return ["CPUExecutionProvider"]
    return [gpu[0], "CPUExecutionProvider"]


def session(device: str = "auto"):
    """The ONNX session, created once (and again if the device setting changes)."""
    device = device if device in DEVICES else "auto"
    with _state.lock:
        if _state.session is not None and _state.wanted == device:
            return _state.session
        ort = _ort()
        path = model_dir() / MODEL_FILE
        if not path.is_file():
            raise LocalAIUnavailable("AI model file missing")
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        providers = _providers(ort, device)
        started = time.monotonic()
        try:
            sess = ort.InferenceSession(str(path), opts, providers=providers)
        except Exception as exc:  # a broken GPU driver must not stop the CPU path
            if providers == ["CPUExecutionProvider"]:
                raise LocalAIUnavailable(f"AI model could not be loaded: {exc}") from exc
            log.warning("GPU AI failed (%s); using the processor", exc)
            _state.error = "Graphics card could not run the AI; using the processor"
            providers = ["CPUExecutionProvider"]
            sess = ort.InferenceSession(str(path), opts, providers=providers)
        used = sess.get_providers()[0]
        _state.session, _state.wanted, _state.provider = sess, device, used
        _state.device = "cpu" if used == "CPUExecutionProvider" else "gpu"
        log.info("Local AI ready on %s in %.2fs", used, time.monotonic() - started)
        return sess


def _run(sess, tile: np.ndarray) -> np.ndarray:
    x = np.ascontiguousarray(tile.transpose(2, 0, 1)[None], dtype=np.float32)
    y = sess.run(None, {sess.get_inputs()[0].name: x})[0][0]
    return y.transpose(1, 2, 0)


def _tile_starts(length: int, tile: int) -> list[int]:
    if length <= tile:
        return [0]
    starts = list(range(0, length - tile, tile))
    starts.append(length - tile)
    return starts


def upscale4x(
    rgb: np.ndarray,
    device: str = "auto",
    job: Job = NO_JOB,
    span: tuple[float, float] = (0.0, 1.0),
    tile: int = TILE,
    tileable: bool = True,
) -> np.ndarray:
    """Upscales an HxWx3 uint8 image 4x; returns uint8 (4H x 4W x 3).

    Tiles overlap by PAD pixels on each side and only each tile's centre is
    kept, so there are no visible tile borders. tileable: the border context
    wraps around to the opposite edge, so a seamless texture stays seamless.
    """
    sess = session(device)
    h, w, _ = rgb.shape
    mode = "wrap" if tileable else "reflect"
    # "reflect" needs a pad smaller than the image; "wrap" does not.
    pad_y = PAD if tileable else min(PAD, h - 1)
    pad_x = PAD if tileable else min(PAD, w - 1)
    src = np.pad(rgb, ((pad_y, pad_y), (pad_x, pad_x), (0, 0)), mode=mode)
    src = src.astype(np.float32) / 255.0
    out = np.empty((h * SCALE, w * SCALE, 3), dtype=np.uint8)
    ys, xs = _tile_starts(h, tile), _tile_starts(w, tile)
    total, done = len(ys) * len(xs), 0
    for y0 in ys:
        for x0 in xs:
            job.check()
            th, tw = min(tile, h - y0), min(tile, w - x0)
            # In padded coordinates the tile starts at (y0 + pad); take pad more on each side.
            res = _run(sess, src[y0 : y0 + th + 2 * pad_y, x0 : x0 + tw + 2 * pad_x])
            core = res[pad_y * SCALE : (pad_y + th) * SCALE, pad_x * SCALE : (pad_x + tw) * SCALE]
            out[y0 * SCALE : (y0 + th) * SCALE, x0 * SCALE : (x0 + tw) * SCALE] = (
                np.clip(core, 0.0, 1.0) * 255.0 + 0.5
            ).astype(np.uint8)
            done += 1
            job.progress(span[0] + (span[1] - span[0]) * done / total, "AI upscale")
    return out


def current_device() -> str:
    """ "gpu" or "cpu" once the AI has run, else "". """
    return _state.device


def reset() -> None:
    """Forgets the session (tests, or after a device change)."""
    with _state.lock:
        _state.session, _state.device, _state.provider, _state.error = None, "", "", ""
