import numpy as np
import pytest
from PIL import Image

from supermats_engine.ops import imaging
from supermats_engine.ops.imaging import Context, StepError, apply_steps


def gradient(w=64, h=32, mode="RGB"):
    x = np.linspace(0, 255, w, dtype=np.uint8)
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[..., 0] = x
    arr[..., 1] = np.linspace(0, 255, h, dtype=np.uint8)[:, None]
    arr[..., 2] = 128
    img = Image.fromarray(arr, "RGB")
    if mode == "RGBA":
        img = img.convert("RGBA")
        img.putalpha(Image.new("L", (w, h), 100))
    return img


def run(img, steps, **kw):
    ctx = Context(**kw)
    return apply_steps(img, steps, ctx), ctx


def test_resize_keeps_aspect():
    out, ctx = run(gradient(), [{"op": "resize", "width": 32}])
    assert out.size == (32, 16)
    assert ctx.logical_size == (32, 16)


def test_resize_max_side():
    out, _ = run(gradient(), [{"op": "resize", "max_side": 16}])
    assert out.size == (16, 8)


def test_upscale_respects_max_px():
    out, ctx = run(gradient(), [{"op": "upscale", "factor": 4}], max_px=128)
    assert out.size == (128, 64)
    assert ctx.limited is True


def test_upscale_keeps_alpha():
    out, _ = run(gradient(mode="RGBA"), [{"op": "upscale", "factor": 2}])
    assert out.mode == "RGBA" and out.size == (128, 64)
    assert out.getchannel("A").getextrema() == (100, 100)


def test_adjust_brightness_and_hue():
    img = Image.new("RGB", (8, 8), (100, 50, 50))
    brighter, _ = run(img, [{"op": "adjust", "brightness": 50}])
    assert brighter.getpixel((0, 0))[0] > 100
    shifted, _ = run(img, [{"op": "adjust", "hue": 120}])
    r, g, _b = shifted.getpixel((0, 0))
    assert g > r  # red moved towards green


def test_rotate_swaps_size():
    out, ctx = run(gradient(), [{"op": "rotate", "angle": 90}])
    assert out.size == (32, 64) and ctx.logical_size == (32, 64)


def test_rotate_rejects_odd_angle():
    with pytest.raises(StepError):
        run(gradient(), [{"op": "rotate", "angle": 45}])


def test_crop_fraction():
    out, _ = run(gradient(), [{"op": "crop", "left": 0.25, "right": 0.75}])
    assert out.size == (32, 32)


def test_seamless_edges_match():
    rng = np.random.default_rng(3)
    img = Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8), "RGB")
    out, _ = run(img, [{"op": "seamless", "blend": 25}])
    arr = np.asarray(out, dtype=np.int16)
    # Wrapping across the right->left edge is as smooth as a step inside.
    edge = np.abs(arr[:, -1] - arr[:, 0]).mean()
    src = np.asarray(img, dtype=np.int16)
    src_edge = np.abs(src[:, -1] - src[:, 0]).mean()
    assert edge < src_edge


def test_randomize_is_repeatable_and_varies():
    img = gradient()
    a, _ = run(img, [{"op": "randomize", "seed": 7}])
    b, _ = run(img, [{"op": "randomize", "seed": 7}])
    c, _ = run(img, [{"op": "randomize", "seed": 8}])
    assert np.array_equal(np.asarray(a), np.asarray(b))
    assert not np.array_equal(np.asarray(a), np.asarray(c))
    assert a.size == img.size


def test_unknown_step_and_empty_steps():
    with pytest.raises(StepError):
        run(gradient(), [{"op": "explode"}])
    with pytest.raises(StepError):
        run(gradient(), [])


def test_preview_tracks_size_without_resampling():
    small = gradient(32, 16)
    out, ctx = run(small, [{"op": "upscale", "factor": 2}], preview=True, logical_size=(1024, 512))
    assert out.size == (32, 16)
    assert ctx.logical_size == (2048, 1024)


def test_save_jpg_flattens_alpha(tmp_path):
    path = tmp_path / "x.jpg"
    imaging.save_image(gradient(mode="RGBA"), str(path), "jpg", 80)
    with Image.open(path) as im:
        assert im.mode == "RGB"


def test_choose_format():
    rgb = gradient()
    assert imaging.choose_format("auto", "a.jpeg", rgb) == "jpg"
    assert imaging.choose_format("auto", "a.tif", rgb) == "png"
    assert imaging.choose_format("auto", "a.jpg", gradient(mode="RGBA")) == "png"
    with pytest.raises(StepError):
        imaging.choose_format("gif", "a.png", rgb)


def test_open_image_drops_opaque_alpha(tmp_path):
    path = tmp_path / "a.png"
    gradient().convert("RGBA").save(path)
    assert imaging.open_image(str(path)).mode == "RGB"


def test_detailed_jpg_saves(tmp_path):
    # Noise compresses badly; Pillow's optimize=True used to fail on this.
    rng = np.random.default_rng(1)
    img = Image.fromarray(rng.integers(0, 255, (1024, 1024, 3), dtype=np.uint8), "RGB")
    path = tmp_path / "noise.jpg"
    imaging.save_image(img, str(path), "jpg", 95)
    with Image.open(path) as im:
        assert im.size == (1024, 1024)


def test_open_preview_is_small_and_reports_full_size(tmp_path):
    path = tmp_path / "big.jpg"
    gradient(2000, 1000).save(path)
    small, full = imaging.open_preview(str(path), 320)
    assert full == (2000, 1000)
    assert max(small.size) == 320
    again, _ = imaging.open_preview(str(path), 320)
    assert again.size == small.size


def _detail(img):
    a = np.asarray(img.convert("L"), dtype=float)
    return float(np.abs(np.diff(a, axis=1)).mean() + np.abs(np.diff(a, axis=0)).mean())


def _pattern(w=48, h=48):
    rng = np.random.default_rng(3)
    arr = (rng.random((h // 4, w // 4, 3)) * 255).astype("uint8")
    return Image.fromarray(arr).resize((w, h), Image.Resampling.BILINEAR)


def test_upscale_sharpen_details_adds_detail():
    plain, _ = run(_pattern(), [{"op": "upscale", "factor": 2, "quality": "basic"}])
    sharp, _ = run(_pattern(), [{"op": "upscale", "factor": 2, "quality": "basic", "enhance": 80}])
    assert sharp.size == plain.size == (96, 96)
    assert _detail(sharp) > _detail(plain) * 1.1


def test_upscale_sharpen_details_keeps_alpha():
    img = _pattern().convert("RGBA")
    out, _ = run(img, [{"op": "upscale", "factor": 2, "quality": "basic", "enhance": 100}])
    assert out.mode == "RGBA" and out.size == (96, 96)


def test_sharpen_details_wraps_around_so_textures_stay_seamless():
    # Wrapping at the edges means sharpening a shifted texture gives the
    # same result shifted: no edge is treated differently, so no seam.
    arr = np.asarray(_pattern(64, 64))
    shifted = np.roll(arr, (20, 30), axis=(0, 1))
    a = np.asarray(imaging.enhance_detail(Image.fromarray(arr), 1.0, 2.0)).astype(int)
    b = np.asarray(imaging.enhance_detail(Image.fromarray(shifted), 1.0, 2.0)).astype(int)
    assert np.abs(np.roll(a, (20, 30), axis=(0, 1)) - b).max() <= 1


def test_upscale_sharpen_details_shows_in_preview():
    small = _pattern(32, 32)
    plain, _ = run(small, [{"op": "upscale", "factor": 4}], preview=True, logical_size=(512, 512))
    sharp, ctx = run(small, [{"op": "upscale", "factor": 4, "enhance": 60}], preview=True, logical_size=(512, 512))
    assert sharp.size == (32, 32) and ctx.logical_size == (2048, 2048)
    assert _detail(sharp) > _detail(plain)
