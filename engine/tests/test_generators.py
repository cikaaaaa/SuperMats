"""Procedural material generators."""

from __future__ import annotations

import os

import numpy as np
import pytest
from PIL import Image

from supermats_engine import handlers
from supermats_engine.jobs import Cancelled, Job
from supermats_engine.ops import generators


@pytest.mark.parametrize("kind", sorted(generators.GENERATORS))
def test_every_generator_tiles_and_gives_height_and_roughness(kind):
    result = generators.generate(kind, {"seed": 2}, 128)
    assert result.color.size == (128, 128) and result.color.mode == "RGB"
    assert result.height.shape == result.roughness.shape == (128, 128)
    assert 0 <= result.height.min() and result.height.max() <= 1
    assert 0 <= result.roughness.min() and result.roughness.max() <= 1
    a = np.asarray(result.color, np.float32)
    # Opposite edges continue like any neighbouring pixels.
    jump_x = np.abs(a[:, 0] - a[:, -1]).mean() / (np.abs(np.diff(a, axis=1)).mean() + 1e-6)
    jump_y = np.abs(a[0] - a[-1]).mean() / (np.abs(np.diff(a, axis=0)).mean() + 1e-6)
    assert jump_x < 2.5 and jump_y < 2.5
    assert result.width_mm > 0


def test_same_seed_same_material_new_seed_new_one():
    a = generators.generate("stone", {"seed": 5}, 96).color
    b = generators.generate("stone", {"seed": 5}, 96).color
    c = generators.generate("stone", {"seed": 6}, 96).color
    assert np.array_equal(np.asarray(a), np.asarray(b))
    assert not np.array_equal(np.asarray(a), np.asarray(c))


def test_settings_change_the_result():
    plain = np.asarray(generators.generate("tiles", {"columns": 2, "rows": 2}, 128).color)
    many = np.asarray(generators.generate("tiles", {"columns": 8, "rows": 8}, 128).color)
    assert not np.array_equal(plain, many)
    red = generators.generate("brick", {"color": "#ff0000", "color2": "#ff0000"}, 64).color
    r, g, b = np.asarray(red, np.float32).reshape(-1, 3).mean(axis=0)
    assert r > g + 40 and r > b + 40


def test_bad_settings_are_tolerated_and_unknown_kind_refused():
    generators.generate("tiles", {"columns": "x", "color": "red", "joint": 999}, 64)
    with pytest.raises(generators.GeneratorError):
        generators.generate("lava", {}, 64)


def test_cancel():
    job = Job(1)
    job.cancel()
    with pytest.raises(Cancelled):
        generators.generate("tiles", {}, 64, job)


def test_preview_handler():
    out = handlers.generate_preview({"kind": "planks", "params": {"seed": 1}, "size": 96})
    assert out["color"].startswith("data:image/")
    assert set(out["maps"]) == {"normal", "roughness", "ao", "height"}
    assert "planks" in out["kinds"]


def test_create_handler_writes_texture_and_maps(tmp_path):
    item = handlers.generate_create(
        {
            "kind": "terrazzo",
            "params": {"seed": 3},
            "size": 256,
            "name": "Lobby terrazzo",
            "width_mm": 600,
            "out_dir": str(tmp_path),
            "maps": ["normal", "roughness"],
        }
    )
    assert item["name"] == "Lobby terrazzo"
    assert item["width_mm"] == 600
    assert set(item["maps"]) == {"normal", "roughness"}
    assert os.path.isfile(item["texture"]) and Image.open(item["texture"]).size == (256, 256)
    assert all(os.path.isfile(p) for p in item["maps"].values())
    assert item["color"].startswith("#") and len(item["color"]) == 7


def test_known_height_is_used_for_the_maps():
    flat = generators.generate("concrete", {}, 64)
    from supermats_engine.ops import pbr

    zero = np.zeros((64, 64), np.float32)
    maps = pbr.generate(flat.color, {}, ("normal",), height=zero)
    n = np.asarray(maps["normal"], np.int32)
    assert np.all(np.abs(n[..., 0] - 127) <= 1) and np.all(np.abs(n[..., 1] - 127) <= 1)


def test_own_image_becomes_a_material_with_estimated_maps(tmp_path):
    src = tmp_path / "photo.png"
    generators.generate("stone", {}, 300).color.save(src)
    preview = handlers.generate_preview({"kind": "image", "src": str(src), "size": 128})
    assert set(preview["maps"]) == {"normal", "roughness", "ao", "height"}
    item = handlers.generate_create(
        {"kind": "image", "src": str(src), "size": 256, "params": {"width_mm": 750},
         "out_dir": str(tmp_path / "out")}
    )
    assert Image.open(item["texture"]).size == (256, 256)
    assert item["width_mm"] == 750
