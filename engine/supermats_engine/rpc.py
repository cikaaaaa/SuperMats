"""Line-based JSON-RPC 2.0 server.

Two transports, same protocol (one JSON object per line):

* socket (used by SketchUp): the engine connects to a loopback port that
  the extension listens on, and first sends a one-time token. This avoids
  Windows stdio handles, which are unreliable for windowed child processes
  started from a GUI app such as SketchUp.
* stdio (development, tests, scripts): stdin/stdout.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import socket
import sys
import time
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
        started = time.monotonic()
        try:
            result = method(params)
            log.info("%s done in %.2fs", msg["method"], time.monotonic() - started)
        except RpcError as exc:
            return _error(req_id, exc.code, exc.message, exc.data)
        except handlers.USER_ERRORS as exc:
            log.info("Method %s refused: %s", msg["method"], exc)
            return _error(req_id, INVALID_PARAMS, str(exc))
        except FileNotFoundError as exc:
            return _error(req_id, INVALID_PARAMS, f"File not found: {exc.filename}")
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


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="supermats-engine")
    parser.add_argument("--connect", help="host:port of the SuperMats extension (loopback)")
    parser.add_argument("--token", default="", help="one-time token sent after connecting")
    parser.add_argument("--log", help="log file path (default: stderr)")
    return parser.parse_args(argv)


def _setup_logging(path: str | None) -> None:
    handler: logging.Handler
    if path:
        handler = logging.FileHandler(path, encoding="utf-8")
    elif sys.stderr is not None:
        handler = logging.StreamHandler(sys.stderr)
    else:
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s engine: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def _serve_socket(address: str, token: str) -> int:
    host, _, port = address.rpartition(":")
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("The engine only connects to this computer (loopback)")
    sock = socket.create_connection((host, int(port)), timeout=15)
    sock.settimeout(None)
    with sock:
        reader = sock.makefile("r", encoding="utf-8", newline="\n")
        writer = sock.makefile("w", encoding="utf-8", newline="\n")
        writer.write(json.dumps({"hello": "supermats-engine", "token": token}) + "\n")
        writer.flush()
        log.info("connected to %s", address)
        try:
            return Server(reader, writer).serve()
        except (ConnectionError, OSError) as exc:
            # SketchUp closed or crashed: nothing left to serve.
            log.info("connection closed (%s); exiting", type(exc).__name__)
            return 0


def _serve_stdio() -> int:
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", newline="\n")
    stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
    return Server(stdin, stdout).serve()


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        _setup_logging(args.log)
    except OSError:
        logging.basicConfig(handlers=[logging.NullHandler()])
    log.info("engine started (%s)", "socket" if args.connect else "stdio")
    try:
        if args.connect:
            return _serve_socket(args.connect, args.token)
        return _serve_stdio()
    except Exception:  # noqa: BLE001 - never show a crash popup; log and exit
        log.error("engine failed:\n%s", traceback.format_exc())
        return 1
