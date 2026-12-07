import io
import json

import numpy as np
import pytest
from PIL import Image

from supermats_engine import handlers
from supermats_engine.jobs import Cancelled, Job
from supermats_engine.ops import pbr
from supermats_engine.rpc import CANCELLED, Server


def bumps(size=128):
    x = np.linspace(0, 8 * np.pi, size)
    v = (np.sin(x)[None, :] * np.sin(x)[:, None] + 1) / 2
    arr = np.stack([v * 200 + 30] * 3, -1).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def test_generates_all_maps_with_right_modes():
    maps = pbr.generate(bumps(), {})
    assert set(maps) == {"height", "normal", "roughness", "ao"}
    assert maps["normal"].mode == "RGB" and maps["roughness"].mode == "L"
    assert all(m.size == (128, 128) for m in maps.values())


def test_flat_image_gives_flat_normal():
    maps = pbr.generate(Image.new("RGB", (64, 64), (120, 120, 120)), {}, ("normal",))
    r, g, b = maps["normal"].getpixel((10, 10))
    assert abs(r - 127) <= 1 and abs(g - 127) <= 1 and b >= 254


def test_normal_strength_changes_result():
    weak = np.asarray(pbr.generate(bumps(), {"normal_strength": 0.5}, ("normal",))["normal"])
    strong = np.asarray(pbr.generate(bumps(), {"normal_strength": 8}, ("normal",))["normal"])
    assert (
        np.abs(strong[..., 0].astype(int) - 128).mean()
        > np.abs(weak[..., 0].astype(int) - 128).mean()
    )


def test_maps_tile_seamlessly_when_source_tiles():
    maps = pbr.generate(bumps(), {}, ("height",))
    h = np.asarray(maps["height"], dtype=int)
    assert np.abs(h[:, 0] - h[:, -1]).mean() < 40


def test_roughness_base():
    smooth = pbr.generate(
        bumps(), {"roughness_base": 0.1, "roughness_variation": 0}, ("roughness",)
    )
    assert smooth["roughness"].getextrema() == (26, 26)


def test_cancel_stops_generation():
    job = Job("x")
    job.cancel()
    with pytest.raises(Cancelled):
        pbr.generate(bumps(), {}, job=job)


def test_generate_and_preview_handlers(tmp_path):
    src = tmp_path / "bumps.png"
    bumps(256).save(src)
    result = handlers.pbr_generate(
        {"src": str(src), "out_dir": str(tmp_path / "out"), "name": "B", "maps": ["normal", "ao"]}
    )
    assert set(result["maps"]) == {"normal", "ao"}
    assert result["maps"]["normal"].endswith("_normal.png")
    preview = handlers.pbr_preview({"src": str(src), "maps": ["roughness"]})
    assert set(preview["maps"]) == {"roughness"}
    assert preview["shaded"].startswith("data:image/")


def test_worker_server_reports_progress_and_can_cancel(tmp_path):
    src = tmp_path / "bumps.png"
    bumps(512).save(src)
    out = io.StringIO()
    server = Server(None, out, workers=1)
    started = server.handle_line(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "pbr.generate",
                "params": {"src": str(src), "out_dir": str(tmp_path)},
            }
        )
    )
    assert started is None  # answered later by the worker
    server.handle_line(json.dumps({"jsonrpc": "2.0", "id": 8, "method": "ping"}))
    server._executor.shutdown(wait=True)
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    final = [m for m in lines if m.get("id") == 7]
    assert final and "result" in final[0]
    assert any(m.get("method") == "progress" and m["params"]["id"] == 7 for m in lines)

    out2 = io.StringIO()
    server2 = Server(None, out2, workers=1)
    job = Job(9)
    job.cancel()
    reply = server2._call(
        "pbr.generate",
        lambda: handlers.pbr_generate({"src": str(src), "out_dir": str(tmp_path)}, job),
        9,
    )
    assert reply["error"]["code"] == CANCELLED
