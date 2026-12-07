import os

import pytest
from PIL import Image

from supermats_engine.library import Library, LibraryError
from supermats_engine.library.store import group_texture_files


def make_image(path, color=(200, 100, 50), size=(32, 16)):
    Image.new("RGB", size, color).save(path)
    return str(path)


@pytest.fixture
def lib(tmp_path):
    return Library(str(tmp_path / "library"))


def test_add_copies_texture_and_makes_thumb(lib, tmp_path):
    src = make_image(tmp_path / "oak.jpg")
    item = lib.add(
        {
            "name": "Oak",
            "category": "Wood",
            "tags": "floor, Oak ,floor",
            "texture": src,
            "width_mm": 1000,
        }
    )
    assert os.path.isfile(item["texture"]) and item["texture"] != src
    assert os.path.isfile(item["thumb"])
    assert item["tags"] == ["floor", "oak"]
    assert (item["px_w"], item["px_h"]) == (32, 16)
    assert item["height_mm"] == pytest.approx(500)


def test_colour_only_material(lib):
    item = lib.add({"name": "Red paint", "color": "#ff0000", "alpha": 0.5})
    assert item["texture"] is None
    with Image.open(item["thumb"]) as im:
        r, g, _b = im.getpixel((0, 0))
        assert r > 250 and 120 < g < 135  # red at 50% over white


def test_search_category_favorites(lib, tmp_path):
    lib.add({"name": "Oak floor", "category": "Wood", "tags": ["warm"]})
    lib.add({"name": "Grey tile", "category": "Tiles", "favorite": True})
    assert [i["name"] for i in lib.list("oak")] == ["Oak floor"]
    assert [i["name"] for i in lib.list("warm")] == ["Oak floor"]
    assert [i["name"] for i in lib.list(category="Tiles")] == ["Grey tile"]
    assert [i["name"] for i in lib.list(favorites=True)] == ["Grey tile"]
    assert [i["name"] for i in lib.list("100%")] == []
    assert lib.categories() == [{"name": "Tiles", "count": 1}, {"name": "Wood", "count": 1}]


def test_update_and_delete(lib):
    item = lib.add({"name": "A"})
    updated = lib.update(item["id"], {"name": "B", "favorite": True, "tags": "x"})
    assert updated["name"] == "B" and updated["favorite"] and updated["tags"] == ["x"]
    folder = os.path.dirname(updated["thumb"])
    lib.delete(item["id"])
    assert not os.path.exists(folder)
    with pytest.raises(LibraryError):
        lib.get(item["id"])


def test_add_requires_name_and_valid_colour(lib):
    with pytest.raises(LibraryError):
        lib.add({"name": " "})
    with pytest.raises(LibraryError):
        lib.add({"name": "x", "color": "red"})
    assert lib.count() == 0
    assert os.listdir(lib.items_dir) == []


def test_import_folder_groups_maps_and_skips_known(lib, tmp_path):
    folder = tmp_path / "pack"
    folder.mkdir()
    make_image(folder / "Wood049_2K_Color.jpg")
    make_image(folder / "Wood049_2K_NormalGL.png")
    make_image(folder / "Wood049_2K_NormalDX.png")
    make_image(folder / "Wood049_2K_Roughness.jpg")
    make_image(folder / "Wood049_2K_Displacement.jpg")
    make_image(folder / "brushed_metal.jpg")
    make_image(folder / "Lonely_Normal.png")
    (folder / "notes.txt").write_text("hi")
    result = lib.import_folder(str(folder), category="Wood")
    assert result["added"] == 2 and result["failed"] == []
    wood = lib.list("wood049")[0]
    assert wood["name"] == "Wood049_2K"
    assert set(wood["maps"]) == {"normal", "roughness"}
    assert lib.list("brushed")[0]["name"] == "brushed_metal"
    again = lib.import_folder(str(folder))
    assert again == {"added": 0, "skipped": 2, "failed": []}


def test_group_prefers_opengl_normals():
    groups = group_texture_files(
        ["a/W_Color.jpg", "a/W_NormalGL.png", "a/W_NormalDX.png", "a/W_ambient_occlusion.png"]
    )
    assert groups == {
        "W": {
            "base": "a/W_Color.jpg",
            "normal": "a/W_NormalGL.png",
            "ao": "a/W_ambient_occlusion.png",
        }
    }


def test_import_missing_folder(lib):
    with pytest.raises(LibraryError):
        lib.import_folder("/no/such/folder")
