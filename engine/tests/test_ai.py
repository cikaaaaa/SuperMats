"""Local AI upscaling (Real-ESRGAN via ONNX Runtime, on the CPU in CI)."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from supermats_engine import handlers
from supermats_engine.ai import local
from supermats_engine.jobs import Cancelled, Job
from supermats_engine.ops import imaging

pytest.importorskip("onnxruntime")


@pytest.fixture(autouse=True)
def fresh_session():
    local.reset()
    yield
    local.reset()


def texture(w=48, h=40):
    """Small brick-like pattern with edges for the model to work on."""
    y, x = np.mgrid[0:h, 0:w]
    lines = ((y % 10) < 2) | (((x + 5 * ((y // 10) % 2)) % 16) < 2)
    rgb = np.stack([150 + 60 * lines, 90 + 110 * lines, 60 + 130 * lines], axis=-1)
    return rgb.astype(np.uint8)


def test_status_reports_model_and_runtime():
    info = local.status()
    assert info["available"] is True
    assert info["model"] == local.MODEL_NAME
    assert info["runtime"]


def test_upscale4x_size_and_cpu_device():
    out = local.upscale4x(texture(), device="cpu")
    assert out.shape == (160, 192, 3)
    assert out.dtype == np.uint8
    assert local.current_device() == "cpu"


def test_tiles_join_without_visible_seams():
    img = texture(64, 64)
    whole = local.upscale4x(img, device="cpu", tile=64).astype(int)
    tiled = local.upscale4x(img, device="cpu", tile=24).astype(int)
    # Tiles see 16 px of context around them, so the result is near-identical.
    assert np.abs(whole - tiled).mean() < 1.5


def test_tileable_texture_stays_seamless():
    img = texture(64, 40)  # repeats exactly every 16 x 20 px... and wraps at 64 x 40
    out = local.upscale4x(img, device="cpu", tile=32, tileable=True).astype(int)
    left, right = out[:, :4], out[:, -4:]
    # Opposite edges continue each other like the source does.
    src_jump = np.abs(img[:, :1].astype(int) - img[:, -1:].astype(int)).mean()
    out_jump = np.abs(left[:, :1] - right[:, -1:]).mean()
    assert out_jump <= src_jump + 12


def test_progress_and_cancel():
    seen = []
    job = Job(1, seen.append)
    job.MIN_INTERVAL_S = 0
    local.upscale4x(texture(64, 64), device="cpu", job=job, tile=32, span=(0.2, 0.6))
    fractions = [m["fraction"] for m in seen]
    assert fractions[-1] == pytest.approx(0.6)
    assert all(0.2 <= f <= 0.6 for f in fractions)
    job.cancel()
    with pytest.raises(Cancelled):
        local.upscale4x(texture(), device="cpu", job=job)


def test_upscale_step_uses_ai_and_target_size():
    img = Image.fromarray(texture(50, 40))
    ctx = imaging.Context(logical_size=img.size)
    out = imaging.upscale(img, {"factor": 3, "quality": "ai", "device": "cpu"}, ctx)
    assert out.size == (150, 120)
    assert ctx.ai_used == "cpu"
    assert ctx.notes == []


def test_upscale_step_keeps_alpha():
    rgba = Image.fromarray(texture(32, 32)).convert("RGBA")
    rgba.putalpha(128)
    ctx = imaging.Context(logical_size=rgba.size)
    out = imaging.upscale(rgba, {"factor": 2, "quality": "auto", "device": "cpu"}, ctx)
    assert out.mode == "RGBA" and out.size == (64, 64)
    assert out.getchannel("A").getextrema() == (128, 128)


def test_missing_model_falls_back_to_basic(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERMATS_MODELS", str(tmp_path))
    img = Image.fromarray(texture())
    ctx = imaging.Context(logical_size=img.size)
    out = imaging.upscale(img, {"factor": 2, "quality": "auto"}, ctx)
    assert out.size == (96, 80)
    assert ctx.ai_used == ""
    assert "Used Basic upscale instead" in ctx.notes[0]
    assert local.status()["available"] is False


def test_unknown_quality_is_a_step_error():
    img = Image.fromarray(texture())
    with pytest.raises(imaging.StepError):
        ctx = imaging.Context(logical_size=img.size)
        imaging.upscale(img, {"factor": 2, "quality": "magic"}, ctx)


def test_process_handler_reports_ai(tmp_path):
    src = tmp_path / "brick.png"
    Image.fromarray(texture()).save(src)
    result = handlers.image_process(
        {
            "src": str(src),
            "out_dir": str(tmp_path / "out"),
            "steps": [{"op": "upscale", "factor": 2, "quality": "ai", "device": "cpu"}],
        }
    )
    assert (result["width"], result["height"]) == (96, 80)
    assert result["ai"] == "cpu"
    assert result["notes"] == []


def test_ai_test_and_compare(tmp_path):
    info = handlers.ai_test({"device": "cpu"})
    assert info["ok"] is True and info["device"] == "cpu"
    src = tmp_path / "brick.png"
    Image.fromarray(texture(96, 96)).save(src)
    cmp = handlers.ai_compare({"src": str(src), "crop": 64})
    assert cmp["size"] == [256, 256]
    assert cmp["basic"].startswith("data:image/") and cmp["ai"].startswith("data:image/")


def test_capabilities_include_local_ai():
    caps = handlers.capabilities({})
    assert caps["local_ai"]["available"] is True
