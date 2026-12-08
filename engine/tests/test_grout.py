"""Tile and plank grout: layouts, building, finding existing grout."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from supermats_engine import handlers
from supermats_engine.ops import generators, grout


def _wood(size=(512, 256)) -> Image.Image:
    y = np.arange(size[1])[:, None]
    x = np.arange(size[0])[None, :]
    g = 128 + 40 * np.sin(y * 0.35 + 3 * np.sin(x * 0.02))
    return Image.fromarray(np.stack([g * 1.2, g * 0.85, g * 0.55], -1).clip(0, 255).astype("uint8"))


@pytest.mark.parametrize("pattern", grout.PATTERNS)
def test_every_pixel_belongs_to_one_tile(pattern):
    st = grout.settings({"pattern": pattern, "tile_w": 600, "tile_h": 150, "joint": 3, "seed": 4})
    lay = grout.layout(st, 1.0, 1024)
    assert (lay.ids >= 0).all()
    assert lay.ids.shape[0] <= 1024 and lay.ids.shape[1] <= 1024
    assert lay.width_mm > 0 and lay.height_mm > 0


def test_stack_repeat_is_whole_tiles():
    st = grout.settings({"pattern": "stack", "tile_w": 600, "tile_h": 300, "joint": 2})
    lay = grout.layout(st, 1.0, 4096)
    assert lay.width_mm % 602 == pytest.approx(0) and lay.height_mm % 302 == pytest.approx(0)


def test_herringbone_planks_all_the_same_size():
    st = grout.settings({"pattern": "herringbone", "tile_w": 600, "tile_h": 150, "joint": 0})
    lay = grout.layout(st, 1.0, 1200)
    counts = np.bincount(lay.ids.ravel())
    assert counts.max() - counts.min() <= counts.max() * 0.02
    assert st.notes == []  # 600 holds 4 widths of 150 exactly


def test_build_has_grout_in_colour_and_relief():
    res = grout.build(
        _wood(),
        600,
        {
            "pattern": "stack",
            "tile_w": 300,
            "tile_h": 300,
            "joint": 4,
            "grout_color": "#202020",
            "variation": 0,
        },
        max_px=600,
    )
    arr = np.asarray(res.color, np.float32)
    joint = res.grout_alpha > 0.9
    assert joint.mean() > 0.01
    assert arr[joint].mean() < 45  # dark joints
    assert res.height[joint].mean() < res.height[~joint].mean() - 0.5  # joints sit lower
    assert res.roughness[joint].mean() > 0.85
    png = grout.grout_png(res, "#202020")
    assert png.mode == "RGBA" and np.asarray(png)[..., 3][joint].min() > 200


def test_tiles_vary_in_tone():
    res = grout.build(
        Image.new("RGB", (256, 256), (150, 150, 150)),
        600,
        {"pattern": "stack", "tile_w": 300, "tile_h": 300, "joint": 0, "variation": 100},
        max_px=600,
    )
    lay_ids = grout.layout(
        grout.settings({"pattern": "stack", "tile_w": 300, "tile_h": 300, "joint": 0}), 1.0, 600
    )
    assert lay_ids.tiles > 4
    assert np.asarray(res.color, np.float32).std() > 3


def test_bad_pattern():
    with pytest.raises(grout.GroutError):
        grout.settings({"pattern": "zigzag"})


def test_finds_grout_in_a_tiled_texture():
    tiles = generators.generate("tiles", {}, 1024).color
    grid = grout.detect(tiles)
    assert grid.found and len(grid.tiles) >= 9
    w, h = grid.tile_px
    assert 180 < w < 260 and 180 < h < 260


def test_finds_grout_in_a_running_bond():
    built = grout.build(
        _wood((800, 400)),
        600,
        {"pattern": "half", "tile_w": 300, "tile_h": 150, "joint": 4, "grout_color": "#eeeeee"},
        max_px=900,
    )
    grid = grout.detect(built.color)
    assert grid.found
    px_per_mm = built.color.width / built.width_mm
    assert grid.tile_px[0] == pytest.approx(300 * px_per_mm, rel=0.12)


def test_plain_texture_has_no_grout():
    plain = generators.generate("concrete", {}, 512).color
    assert not grout.detect(plain).found


def test_manual_grid():
    grid = grout.detect(Image.new("RGB", (400, 200), "white"), cols=4, rows=2)
    assert len(grid.tiles) == 8


def test_handlers_detect_preview_create(tmp_path):
    src = tmp_path / "tiles.png"
    generators.generate("tiles", {}, 512).color.save(src)
    det = handlers.grout_detect({"src": str(src)})
    assert det["found"] and det["overlay"].startswith("data:image/")
    params = {"pattern": "half", "tile_w": 600, "tile_h": 300, "joint": 3, "remove_grout": True}
    prev = handlers.grout_preview({"src": str(src), "width_mm": 1200, "params": params})
    assert set(prev["maps"]) == {"normal", "roughness", "ao"} and prev["width_mm"] > 0
    out = handlers.grout_create(
        {
            "src": str(src),
            "width_mm": 1200,
            "params": params,
            "out_dir": str(tmp_path / "o"),
            "name": "Tiles + grout",
            "grout_png": True,
            "max_px": 1024,
        }
    )
    with Image.open(out["texture"]) as img:
        assert max(img.size) <= 1024
    assert out["grout_png"].endswith("_grout.png")
    assert out["width_mm"] == pytest.approx(prev["width_mm"], rel=0.01)


def test_detect_finds_half_joints_at_the_edges():
    # A seamless 2 x 2 tile texture: half a joint on every edge.
    size, pitch = 240, 120
    y, x = np.mgrid[0:size, 0:size]
    joint = (
        ((x % pitch) < 3)
        | ((x % pitch) >= pitch - 3)
        | ((y % pitch) < 3)
        | ((y % pitch) >= pitch - 3)
    )
    v = np.where(joint, 70, 200 + (x * 7 + y * 13) % 30).astype(np.uint8)
    grid = grout.detect(Image.fromarray(np.dstack([v] * 3)))
    assert grid.found
    assert len(grid.tiles) == 4
    assert abs(grid.tile_px[0] - 112) <= 4


@pytest.mark.parametrize("turn", [False, True])
def test_detect_planks_either_way(turn):
    img = generators.generate("planks", {"planks": 6, "segments": 2}, 512).color
    if turn:
        img = img.transpose(Image.Transpose.TRANSPOSE)
    grid = grout.detect(img)
    assert grid.found
    assert grid.vertical is not turn  # the generator's planks run up and down
    w, h = grid.tile_px
    assert (h > 2 * w) is not turn
    # Clean planks always come out lying along x, like the new ones.
    for tile in grout.clean_tiles(img, grid):
        assert tile.width > tile.height


def test_veins_and_grain_are_not_grout():
    for kind in ("marble", "concrete", "terrazzo"):
        img = generators.generate(kind, {}, 512).color
        assert not grout.detect(img).found, kind
        assert not grout.detect(img.transpose(Image.Transpose.TRANSPOSE)).found, kind
