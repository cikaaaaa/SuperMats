"""Start the built engine the way SketchUp does and check it answers.

On Windows the engine is started with no console (DETACHED_PROCESS) and with
stdin/stdout/stderr pipes, like a child of a GUI app such as SketchUp.

Usage: python tools/smoke_engine.py [path/to/supermats-engine.exe]
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "extension" / "supermats" / "bin" / "supermats-engine" / "supermats-engine.exe"


def main() -> int:
    exe = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    flags = subprocess.DETACHED_PROCESS if sys.platform == "win32" else 0
    requests = (
        '{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
        '{"jsonrpc":"2.0","id":2,"method":"shutdown"}\n'
    )
    proc = subprocess.run(
        [str(exe)], input=requests.encode(), capture_output=True,
        creationflags=flags, timeout=60,
    )
    out = proc.stdout.decode("utf-8", "replace")
    err = proc.stderr.decode("utf-8", "replace")
    print("exit code:", proc.returncode)
    print("stdout:", out.strip())
    print("stderr:", err.strip())
    replies = [json.loads(line) for line in out.splitlines() if line.strip()]
    ok = bool(replies) and replies[0].get("result", {}).get("pong") is True
    print("SMOKE TEST", "PASSED" if ok else "FAILED")
    return 0 if ok and proc.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
