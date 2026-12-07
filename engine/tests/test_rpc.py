import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from supermats_engine.providers import registry
from supermats_engine.providers.base import CostEstimate, Provider
from supermats_engine.rpc import Server

ENGINE_DIR = Path(__file__).resolve().parents[1]


def call(server, payload):
    return server.handle_line(json.dumps(payload))


@pytest.fixture
def server():
    return Server(io.StringIO(), io.StringIO())


def test_ping(server):
    reply = call(server, {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}})
    assert reply["id"] == 1
    assert reply["result"]["pong"] is True


def test_unknown_method(server):
    reply = call(server, {"jsonrpc": "2.0", "id": 2, "method": "nope"})
    assert reply["error"]["code"] == -32601


def test_parse_error(server):
    reply = server.handle_line("{not json")
    assert reply["error"]["code"] == -32700


def test_invalid_params(server):
    reply = call(server, {"jsonrpc": "2.0", "id": 3, "method": "ping", "params": [1]})
    assert reply["error"]["code"] == -32602


def test_notification_has_no_reply(server):
    assert call(server, {"jsonrpc": "2.0", "method": "ping"}) is None


def test_leading_bom_is_ignored(server):
    reply = server.handle_line('\ufeff{"jsonrpc":"2.0","id":9,"method":"ping"}')
    assert reply["result"]["pong"] is True


def test_blank_line_ignored(server):
    assert server.handle_line("   \n") is None


def test_handler_exception_becomes_internal_error(server):
    def boom(_):
        raise ValueError("bad")
    server.methods["boom"] = boom
    reply = call(server, {"jsonrpc": "2.0", "id": 4, "method": "boom"})
    assert reply["error"]["code"] == -32603
    assert "bad" in reply["error"]["message"]


def test_shutdown_stops_serving():
    stdin = io.StringIO(
        '{"jsonrpc":"2.0","id":1,"method":"shutdown"}\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n'
    )
    stdout = io.StringIO()
    Server(stdin, stdout).serve()
    lines = stdout.getvalue().splitlines()
    assert len(lines) == 1


def test_process_round_trip():
    proc = subprocess.run(
        [sys.executable, "-m", "supermats_engine"],
        input='{"jsonrpc":"2.0","id":7,"method":"ping"}\n'
              '{"jsonrpc":"2.0","id":8,"method":"shutdown"}\n',
        capture_output=True, text=True, encoding="utf-8", cwd=ENGINE_DIR, timeout=30,
    )
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert replies[0]["result"]["pong"] is True
    assert replies[1]["result"]["ok"] is True
    assert proc.returncode == 0


def test_provider_registry():
    @registry.register
    class Dummy(Provider):
        name = "dummy-test"
        operations = ["upscale"]
        cloud = False

        def check_credentials(self):
            return True

        def estimate_cost(self, operation, width, height, **options):
            return CostEstimate(0.0)

    assert "dummy-test" in registry.available()
    provider = registry.get("dummy-test")
    assert provider.estimate_cost("upscale", 10, 10).usd == 0.0
    with pytest.raises(KeyError):
        registry.get("missing")


def test_socket_transport_round_trip(tmp_path):
    import socket

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(20)
    port = server.getsockname()[1]
    log_file = tmp_path / "engine.log"
    proc = subprocess.Popen(
        [sys.executable, "-m", "supermats_engine", "--connect", f"127.0.0.1:{port}",
         "--token", "secret", "--log", str(log_file)],
        cwd=ENGINE_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        conn, _ = server.accept()
        conn.settimeout(20)
        reader = conn.makefile("r", encoding="utf-8")
        writer = conn.makefile("w", encoding="utf-8")
        hello = json.loads(reader.readline())
        assert hello["token"] == "secret"
        writer.write('{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
                     '{"jsonrpc":"2.0","id":2,"method":"shutdown"}\n')
        writer.flush()
        assert json.loads(reader.readline())["result"]["pong"] is True
        assert json.loads(reader.readline())["result"]["ok"] is True
        assert proc.wait(timeout=20) == 0
        assert "connected to" in log_file.read_text(encoding="utf-8")
    finally:
        proc.kill()
        server.close()


def test_socket_refuses_non_loopback():
    from supermats_engine.rpc import main

    assert main(["--connect", "example.com:80", "--token", "x"]) == 1
