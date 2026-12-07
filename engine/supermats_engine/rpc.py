"""Line-based JSON-RPC 2.0 server over stdin/stdout.

stdout carries only protocol messages; logs go to stderr, which the Ruby
side writes into the SuperMats log file.
"""

from __future__ import annotations

import io
import json
import logging
import os
import sys
import traceback
from collections.abc import Callable
from typing import Any, TextIO

from . import handlers

log = logging.getLogger("supermats_engine")

# JSON-RPC 2.0 error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class Server:
    def __init__(self, stdin: TextIO, stdout: TextIO):
        self.stdin = stdin
        self.stdout = stdout
        self.running = True
        self.methods: dict[str, Callable[[dict], Any]] = dict(handlers.METHODS)
        self.methods["shutdown"] = self._shutdown

    def _shutdown(self, _params: dict) -> dict:
        self.running = False
        return {"ok": True}

    def handle_line(self, line: str) -> dict | None:
        # Some tools (e.g. Windows PowerShell) prefix piped text with a BOM.
        line = line.lstrip("\ufeff").strip()
        if not line:
            return None
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            return _error(None, PARSE_ERROR, f"Parse error: {exc}")
        if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
            return _error(msg.get("id") if isinstance(msg, dict) else None,
                          INVALID_REQUEST, "Invalid request")

        req_id = msg.get("id")
        method = self.methods.get(msg["method"])
        if method is None:
            return _error(req_id, METHOD_NOT_FOUND, f"Unknown method: {msg['method']}")
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            return _error(req_id, INVALID_PARAMS, "params must be an object")
        try:
            result = method(params)
        except RpcError as exc:
            return _error(req_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # noqa: BLE001 - report every failure to the caller
            log.error("Method %s failed:\n%s", msg["method"], traceback.format_exc())
            return _error(req_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")
        if req_id is None:
            return None  # notification: no reply
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def serve(self) -> int:
        for line in self.stdin:
            reply = self.handle_line(line)
            if reply is not None:
                self.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
                self.stdout.flush()
            if not self.running:
                break
        return 0


def _error(req_id: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _std_stream(fd: int, mode: str):
    """Binary stream for stdin (0), stdout (1) or stderr (2).

    The packaged engine is a windowed build so no console window flashes when
    SketchUp starts it. In a windowed process Python may set sys.stdin/stdout
    to None even though the parent passed pipes, so on Windows fall back to the
    pipe handles from GetStdHandle.
    """
    stream = (sys.stdin, sys.stdout, sys.stderr)[fd]
    if stream is not None:
        return stream.buffer
    if sys.platform == "win32":
        import ctypes
        import msvcrt

        std_ids = (-10, -11, -12)  # STD_INPUT/OUTPUT/ERROR_HANDLE
        handle = ctypes.windll.kernel32.GetStdHandle(std_ids[fd])
        if handle in (0, -1, None):
            raise OSError(f"No standard handle {fd}; the engine must be started by SuperMats")
        flags = os.O_RDONLY if "r" in mode else os.O_WRONLY
        fd = msvcrt.open_osfhandle(handle, flags | os.O_BINARY)
    return open(fd, mode, closefd=False)


def main() -> int:
    try:
        err = io.TextIOWrapper(_std_stream(2, "wb"), encoding="utf-8", line_buffering=True)
    except OSError:
        err = io.StringIO()  # no stderr: logs are dropped, protocol still works
    logging.basicConfig(stream=err, level=logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    # Force UTF-8 and '\n' line endings on every platform (Windows included).
    stdin = io.TextIOWrapper(_std_stream(0, "rb"), encoding="utf-8", newline="\n")
    stdout = io.TextIOWrapper(_std_stream(1, "wb"), encoding="utf-8", newline="\n")
    log.info("engine started")
    return Server(stdin, stdout).serve()
