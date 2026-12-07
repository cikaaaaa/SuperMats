"""Seamless tiling on the whole material, and repeat-free textures."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from supermats_engine import handlers
from supermats_engine.jobs import Cancelled, Job
from supermats_engine.ops import imaging, tiling


def pattern(w=160, h=120, seed=0, gradient=0.0):
    """Smooth random texture (blobs), optionally lit from one side."""
    rng = np.random.default_rng(seed)
    small = rng.random((h // 8, w // 8, 3)) * 255
    img = Image.fromarray(small.astype(np.uint8)).resize((w, h), Image.Resampling.BICUBIC)
    arr = np.asarray(img, np.float32) * 0.6 + 50
    if gradient:
        arr *= (1 - gradient / 2 + gradient * np.linspace(0, 1, w))[None, :, None]
    return arr


def wrap_jump(arr):
    """Step across the wrap-around edges relative to normal neighbour steps."""
    x = np.abs(arr[:, 0] - arr[:, -1]).mean() / np.abs(np.diff(arr, axis=1)).mean()
    y = np.abs(arr[0] - arr[-1]).mean() / np.abs(np.diff(arr, axis=0)).mean()
    return x, y


def test_source_does_not_tile():
    x, y = wrap_jump(pattern())
    assert x > 4 and y > 4


def test_make_tileable_joins_opposite_edges():
    out = tiling.make_tileable(pattern(), pixels=(24, 18))
    assert out.shape == (102, 136, 3)
    x, y = wrap_jump(out)
    assert x < 2.0 and y < 2.0


def test_closed_cut_returns_to_its_start():
    cost = np.random.default_rng(3).random((40, 12))
    path = tiling._min_cut(cost, closed=True)
    assert path[0] == path[-1]
    assert np.all(np.abs(np.diff(path)) <= 1)


def test_even_lighting_removes_a_gradient():
    arr = pattern(gradient=0.8)
    before = arr[:, :40].mean() / arr[:, -40:].mean()
    after_arr = tiling.even_lighting(arr, 1.0)
    after = after_arr[:, :40].mean() / after_arr[:, -40:].mean()
    assert before < 0.75
    assert abs(after - 1) < abs(before - 1) / 3


def test_reduce_spots_tones_down_a_dark_mark():
    arr = np.full((128, 128, 3), 150, np.float32) + pattern(128, 128) * 0.1
    arr[54:74, 54:74] = 30
    out = tiling.reduce_spots(arr, 1.0)
    assert out[64, 64, 0] > arr[64, 64, 0] + 20
    assert abs(out[5, 5, 0] - arr[5, 5, 0]) < 10


def test_synthesize_is_larger_tileable_and_repeatable():
    src = pattern(120, 120, seed=1)
    out = tiling.synthesize(src, 2.0, seed=7)
    assert out.shape == (240, 240, 3)
    x, y = wrap_jump(out)
    assert x < 2.0 and y < 2.0
    assert np.array_equal(out, tiling.synthesize(src, 2.0, seed=7))
    assert not np.array_equal(out, tiling.synthesize(src, 2.0, seed=8))


def test_synthesize_can_be_cancelled():
    job = Job(1)
    job.cancel()
    with pytest.raises(Cancelled):
        tiling.synthesize(pattern(120, 120), 2.0, job=job)


def img(w=160, h=120):
    return Image.fromarray(pattern(w, h).astype(np.uint8))


def test_smart_seamless_step_scales_the_material_down_with_the_trim():
    src = img()
    ctx = imaging.Context(logical_size=src.size)
    out = imaging.seamless(src, {"mode": "smart", "blend": 25}, ctx)
    assert out.size == (136, 102)
    assert ctx.logical_size == (136, 102)
    assert ctx.world_scale == pytest.approx((136 / 160, 102 / 120))
    x, y = wrap_jump(np.asarray(out, np.float32))
    assert x < 2.0 and y < 2.0


def test_join_offset_moves_the_content():
    src = img()
    a = imaging.seamless(src, {"mode": "smart"}, imaging.Context(logical_size=src.size))
    b = imaging.seamless(
        src, {"mode": "smart", "offset_x": 0.5}, imaging.Context(logical_size=src.size)
    )
    assert a.size == b.size and not np.array_equal(np.asarray(a), np.asarray(b))


def test_older_blend_modes_keep_size():
    src = img()
    ctx = imaging.Context(logical_size=src.size)
    assert imaging.seamless(src, {"mode": "organic"}, ctx).size == src.size
    assert ctx.world_scale == (1.0, 1.0)


def test_norepeat_step_grows_the_material():
    src = img(120, 120)
    ctx = imaging.Context(logical_size=src.size)
    out = imaging.norepeat(src, {"factor": 2, "seed": 3}, ctx)
    assert out.size == (240, 240)
    assert ctx.world_scale == pytest.approx((2.0, 2.0))


def test_norepeat_respects_the_size_limit():
    src = img(120, 120)
    ctx = imaging.Context(logical_size=src.size, max_px=180)
    out = imaging.norepeat(src, {"factor": 3}, ctx)
    assert max(out.size) <= 180 and ctx.limited


def test_crop_reports_world_scale_and_process_returns_it(tmp_path):
    path = tmp_path / "t.png"
    img().save(path)
    result = handlers.image_process(
        {
            "src": str(path),
            "out_dir": str(tmp_path / "out"),
            "steps": [
                {"op": "crop", "left": 0, "top": 0, "right": 0.5, "bottom": 1},
                {"op": "seamless", "mode": "smart", "blend": 25},
            ],
        }
    )
    assert result["world_scale"][0] == pytest.approx(0.5 * (68 / 80), rel=0.02)
    assert result["world_scale"][1] == pytest.approx(102 / 120, rel=0.02)


def test_preview_shows_tiling_without_changing_the_reported_size_logic():
    src = img()
    ctx = imaging.Context(preview=True, logical_size=(1600, 1200))
    imaging.apply_steps(src, [{"op": "seamless", "mode": "smart"}], ctx)
    assert ctx.logical_size == (1360, 1020)
