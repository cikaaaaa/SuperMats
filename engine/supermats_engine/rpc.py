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
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TextIO

from . import handlers
from .jobs import Cancelled, Job

log = logging.getLogger("supermats_engine")

# JSON-RPC 2.0 error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
CANCELLED = -32800  # request cancelled by the extension

# Two heavy jobs at once at most: 8K images use a lot of memory.
WORKERS = 2


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class Server:
    """JSON-RPC server.

    With workers > 0 (the real engine), heavy methods run on worker threads
    so the engine keeps answering (previews, cancel) while they work, and
    replies may come back in a different order (matched by id). With
    workers=0 (tests) every request is answered before handle_line returns.
    """

    def __init__(self, stdin: TextIO | None, stdout: TextIO | None, workers: int = 0):
        self.stdin = stdin
        self.stdout = stdout
        self.running = True
        self.methods: dict[str, Callable[..., Any]] = dict(handlers.METHODS)
        self.methods["shutdown"] = self._shutdown
        self.methods["job.cancel"] = self._cancel
        self._write_lock = threading.Lock()
        self._jobs: dict[Any, Job] = {}
        self._executor = ThreadPoolExecutor(max_workers=workers) if workers else None

    def _shutdown(self, _params: dict) -> dict:
        self.running = False
        for job in list(self._jobs.values()):
            job.cancel()
        return {"ok": True}

    def _cancel(self, params: dict) -> dict:
        job = self._jobs.get(params.get("id"))
        if job:
            job.cancel()
        return {"cancelled": job is not None}

    def write(self, message: dict) -> None:
        with self._write_lock:
            self.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.stdout.flush()

    def _notify_progress(self, params: dict) -> None:
        try:
            self.write({"jsonrpc": "2.0", "method": "progress", "params": params})
        except (OSError, ValueError):
            pass  # connection gone; the job will be cancelled at shutdown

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
            return _error(
                msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "Invalid request"
            )

        req_id = msg.get("id")
        method = self.methods.get(msg["method"])
        if method is None:
            return _error(req_id, METHOD_NOT_FOUND, f"Unknown method: {msg['method']}")
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            return _error(req_id, INVALID_PARAMS, "params must be an object")
        if msg["method"] in handlers.JOB_METHODS:
            job = Job(req_id, self._notify_progress if self._executor else None)
            if self._executor:
                self._jobs[req_id] = job
                self._executor.submit(self._run_job, msg["method"], method, params, req_id, job)
                return None
            return self._call(msg["method"], lambda: method(params, job), req_id)
        return self._call(msg["method"], lambda: method(params), req_id)

    def _run_job(self, name: str, method: Callable, params: dict, req_id: Any, job: Job) -> None:
        try:
            reply = self._call(name, lambda: method(params, job), req_id)
            if reply is not None:
                self.write(reply)
        except (OSError, ValueError) as exc:
            log.info("could not send reply for %s: %s", name, exc)
        finally:
            self._jobs.pop(req_id, None)

    def _call(self, name: str, fn: Callable[[], Any], req_id: Any) -> dict | None:
        started = time.monotonic()
        try:
            result = fn()
            log.info("%s done in %.2fs", name, time.monotonic() - started)
        except Cancelled:
            log.info("%s cancelled after %.2fs", name, time.monotonic() - started)
            return _error(req_id, CANCELLED, "Cancelled")
        except RpcError as exc:
            return _error(req_id, exc.code, exc.message, exc.data)
        except handlers.USER_ERRORS as exc:
            log.info("Method %s refused: %s", name, exc)
            return _error(req_id, INVALID_PARAMS, str(exc))
        except FileNotFoundError as exc:
            return _error(req_id, INVALID_PARAMS, f"File not found: {exc.filename}")
        except Exception as exc:  # noqa: BLE001 - report every failure to the caller
            log.error("Method %s failed:\n%s", name, traceback.format_exc())
            return _error(req_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")
        if req_id is None:
            return None  # notification: no reply
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def serve(self) -> int:
        try:
            for line in self.stdin:
                reply = self.handle_line(line)
                if reply is not None:
                    self.write(reply)
                if not self.running:
                    break
        finally:
            for job in list(self._jobs.values()):
                job.cancel()
            if self._executor:
                self._executor.shutdown(wait=True, cancel_futures=True)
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
            return Server(reader, writer, workers=WORKERS).serve()
        except (ConnectionError, OSError) as exc:
            # SketchUp closed or crashed: nothing left to serve.
            log.info("connection closed (%s); exiting", type(exc).__name__)
            return 0


def _serve_stdio() -> int:
    stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", newline="\n")
    stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="\n")
    return Server(stdin, stdout, workers=WORKERS).serve()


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
