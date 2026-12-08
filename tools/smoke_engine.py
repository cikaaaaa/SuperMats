"""Start the built engine the way SketchUp does and check it answers.

Like the extension, this listens on a random loopback port, starts the
engine detached from any console (on Windows) with --connect and a one-time
token, and talks JSON-RPC over that connection. The engine's own stdio is
not used.

Usage: python tools/smoke_engine.py [path/to/supermats-engine.exe]
"""

from __future__ import annotations

import json
import re
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def _default_exe() -> Path:
    text = (ROOT / "extension" / "supermats.rb").read_text(encoding="utf-8")
    version = re.search(r"VERSION\s*=\s*'([^']+)'", text).group(1)
    return ROOT / "extension" / "supermats" / "bin" / f"engine-{version}" / "supermats-engine.exe"


def _tiles_png(path: Path, size: int = 240) -> None:
    """A 2 × 2 tile picture with dark joints, written with the standard library."""
    import struct
    import zlib

    def px(x: int, y: int) -> bytes:
        joint = min(x % (size // 2), y % (size // 2)) < 3 or max(x % (size // 2), y % (size // 2)) >= size // 2 - 3
        v = 70 if joint else 200 + (x * 7 + y * 13) % 30
        return bytes((v, v, v))

    raw = b"".join(b"\x00" + b"".join(px(x, y) for x in range(size)) for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def main() -> int:
    exe = Path(sys.argv[1]) if len(sys.argv) > 1 else _default_exe()
    flags = subprocess.DETACHED_PROCESS if sys.platform == "win32" else 0
    token = secrets.token_hex(16)
    log_file = Path(tempfile.mkdtemp()) / "engine.log"
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(30)
    port = server.getsockname()[1]
    proc = subprocess.Popen(
        [str(exe), "--connect", f"127.0.0.1:{port}", "--token", token, "--log", str(log_file)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    ok = False
    try:
        conn, _ = server.accept()
        conn.settimeout(30)
        reader = conn.makefile("r", encoding="utf-8")
        writer = conn.makefile("w", encoding="utf-8")
        hello = json.loads(reader.readline())
        print("hello token matches:", hello.get("token") == token)
        writer.write('{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
        writer.flush()
        ping = reader.readline().strip()
        print("ping reply:", ping)
        # Local AI: load the bundled model and upscale a test tile (GPU if usable).
        conn.settimeout(120)
        writer.write('{"jsonrpc":"2.0","id":2,"method":"ai.test","params":{"device":"auto"}}\n')
        writer.flush()
        ai = {}
        while True:
            msg = json.loads(reader.readline())
            if msg.get("id") == 2:
                ai = msg.get("result") or msg
                break
        print("local AI:", json.dumps(ai))
        # Supplier import: bundled pdfium renders a PDF and the text reader reads labels.
        writer.write('{"jsonrpc":"2.0","id":4,"method":"supplier.test","params":{}}\n')
        writer.flush()
        supplier = {}
        while True:
            msg = json.loads(reader.readline())
            if msg.get("id") == 4:
                supplier = msg.get("result") or msg
                break
        print("supplier import:", json.dumps(supplier))
        # Grout: find the joints in a tile picture and lay it out in herringbone.
        tiles_png = log_file.parent / "tiles.png"
        _tiles_png(tiles_png)
        grout_params = {"src": str(tiles_png), "width_mm": 1200,
                        "params": {"tile_w": 600, "tile_h": 150, "joint": 3, "pattern": "herringbone", "remove_grout": True}}
        for rid, method, params in ((5, "grout.detect", {"src": str(tiles_png), "params": {}}),
                                    (6, "grout.preview", grout_params)):
            writer.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) + "\n")
            writer.flush()
        grout_replies = {}
        while len(grout_replies) < 2:
            msg = json.loads(reader.readline())
            if msg.get("id") in (5, 6):
                grout_replies[msg["id"]] = msg.get("result") or msg
        found = grout_replies[5]
        preview = grout_replies[6]
        grout_ok = found.get("found") is True and len(found.get("tiles", [])) == 4 and bool(preview.get("color"))
        print("grout:", json.dumps({"found": found.get("found"), "tiles": len(found.get("tiles", [])),
                                    "preview_tiles": preview.get("tiles"), "error": preview.get("error")}))
        writer.write('{"jsonrpc":"2.0","id":3,"method":"shutdown"}\n')
        writer.flush()
        code = proc.wait(timeout=30)
        print("exit code:", code)
        pong = json.loads(ping)["result"]["pong"] is True
        ai_ok = ai.get("ok") is True
        if not ai_ok:
            print("WARNING: Local AI did not run:", ai.get("reason"))
        supplier_ok = supplier.get("ok") is True
        ok = hello.get("token") == token and pong and code == 0 and ai_ok and supplier_ok and grout_ok
    except Exception as exc:  # noqa: BLE001
        print("error:", repr(exc))
    finally:
        if proc.poll() is None:
            proc.kill()
        server.close()
    if log_file.exists():
        print("engine.log:\n" + log_file.read_text(encoding="utf-8").strip())
    print("SMOKE TEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
