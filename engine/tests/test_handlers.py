import json

from PIL import Image

from supermats_engine import handlers
from supermats_engine.rpc import INVALID_PARAMS, Server


def call(method, params):
    server = Server(None, None)
    return server.handle_line(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    )


def test_capabilities_lists_operations():
    caps = handlers.capabilities({})
    assert "seamless" in caps["operations"] and caps["library"] is True


def test_process_writes_new_file(tmp_path):
    src = tmp_path / "src.jpg"
    Image.new("RGB", (40, 20), (10, 20, 30)).save(src)
    before = src.read_bytes()
    reply = call(
        "image.process",
        {
            "src": str(src),
            "out_dir": str(tmp_path / "out"),
            "name": "My:Mat",
            "steps": [{"op": "resize", "width": 20}],
            "format": "auto",
        },
    )
    result = reply["result"]
    assert result["width"] == 20 and result["height"] == 10 and result["format"] == "jpg"
    assert "My_Mat-" in result["path"]
    assert src.read_bytes() == before  # original untouched


def test_preview_returns_data_urls(tmp_path):
    src = tmp_path / "src.png"
    Image.new("RGB", (1000, 500), (10, 20, 30)).save(src)
    result = call(
        "image.preview",
        {"src": str(src), "steps": [{"op": "upscale", "factor": 2}], "max_px": 1024},
    )["result"]
    assert result["before"].startswith("data:image/")
    assert result["source_size"] == [1000, 500]
    assert result["result_size"] == [1024, 512] and result["limited"] is True


def test_user_errors_are_invalid_params(tmp_path):
    reply = call("image.process", {"src": str(tmp_path / "missing.png"), "out_dir": str(tmp_path)})
    assert reply["error"]["code"] == INVALID_PARAMS
    bad = tmp_path / "bad.png"
    bad.write_text("not an image")
    reply = call("image.info", {"src": str(bad)})
    assert reply["error"]["code"] == INVALID_PARAMS
    reply = call("library.get", {"root": str(tmp_path / "lib"), "id": "nope"})
    assert reply["error"]["code"] == INVALID_PARAMS


def test_library_round_trip(tmp_path):
    root = str(tmp_path / "lib")
    added = call("library.add", {"root": root, "item": {"name": "Oak", "category": "Wood"}})[
        "result"
    ]
    listed = call("library.list", {"root": root, "query": "oak"})["result"]
    assert listed["total"] == 1 and listed["items"][0]["id"] == added["id"]
    assert listed["categories"] == [{"name": "Wood", "count": 1}]


def test_convert_only_needs_explicit_format(tmp_path):
    src = tmp_path / "src.png"
    Image.new("RGB", (8, 8), (1, 2, 3)).save(src)
    params = {"src": str(src), "out_dir": str(tmp_path / "out"), "steps": []}
    assert call("image.process", params)["error"]["code"] == INVALID_PARAMS
    result = call("image.process", {**params, "format": "jpg", "quality": 70})["result"]
    assert result["format"] == "jpg" and result["path"].endswith(".jpg")
