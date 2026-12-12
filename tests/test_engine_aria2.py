"""aria2 门面：RPC 状态映射、属性兼容与不可用时回退内置。"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.engines import aria2 as aria2_mod
from core.engines.types import EngineUnavailable


class _RpcHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    calls = 0
    methods = []

    def log_message(self, *_args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length))
        method = payload.get("method")
        _RpcHandler.methods.append(method)
        result = None
        if method == "aria2.getVersion":
            result = {"version": "1.37.0"}
        elif method == "aria2.addUri":
            result = "gid-1"
        elif method == "aria2.tellStatus":
            _RpcHandler.calls += 1
            step = _RpcHandler.calls
            status = "complete" if step >= 3 else "active"
            completed = 100 if status == "complete" else (80 if step == 2 else 50)
            bitfield = "ff" if status == "complete" else ("3f" if step == 2 else "0f")
            result = {
                "gid": "gid-1", "status": status, "totalLength": "100",
                "completedLength": str(completed), "downloadSpeed": "10",
                "connections": "4", "bitfield": bitfield,
                "files": [{"path": _RpcHandler.part_path}],
                "errorCode": "0", "errorMessage": "",
            }
        elif method in ("aria2.remove", "aria2.removeDownloadResult",
                        "aria2.pause", "aria2.unpause"):
            result = "OK"
        body = json.dumps(
            {"jsonrpc": "2.0", "id": payload.get("id"), "result": result}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def rpc_server(tmp_path):
    part = tmp_path / "file.bin.part"
    part.write_bytes(b"x" * 100)
    _RpcHandler.calls = 0
    _RpcHandler.methods = []
    _RpcHandler.part_path = str(part)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RpcHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], part
    finally:
        server.shutdown()
        server.server_close()


def test_aria2_downloader_maps_status_and_publishes(rpc_server, monkeypatch):
    port, part = rpc_server

    def fake_ensure(self):
        self._port = port
        self._secret = "test"

    monkeypatch.setattr(
        aria2_mod.Aria2Downloader, "_ensure_daemon", fake_ensure)
    downloader = aria2_mod.Aria2Downloader(
        "https://example.com/file.bin", str(part.parent), max_workers=4)
    downloader.probe()
    assert downloader.total_size == 100
    assert downloader.probed is True

    downloader.start()
    assert downloader.completed is True
    assert downloader.error is None
    assert downloader.percent == 100.0
    final = part.parent / "file.bin"
    assert final.is_file()
    assert downloader.filepath == str(final)

    lanes, total = downloader.lane_snapshot()
    assert total == 100
    assert lanes == [(0, 100, 100)]


def test_pause_and_resume_issue_rpc(rpc_server, monkeypatch):
    import time

    port, part = rpc_server

    def fake_ensure(self):
        self._port = port
        self._secret = "test"

    monkeypatch.setattr(
        aria2_mod.Aria2Downloader, "_ensure_daemon", fake_ensure)
    downloader = aria2_mod.Aria2Downloader(
        "https://example.com/file.bin", str(part.parent), max_workers=2)
    downloader.probe()
    downloader.pause()
    time.sleep(0.3)
    assert downloader.is_paused() is True
    downloader.resume()
    time.sleep(0.3)
    assert downloader.is_paused() is False
    assert "aria2.pause" in _RpcHandler.methods
    assert "aria2.unpause" in _RpcHandler.methods


def test_provider_unavailable_without_binary(monkeypatch):
    monkeypatch.setattr(aria2_mod, "find", lambda *_a, **_k: (None, ""))
    provider = aria2_mod.Aria2Provider()
    ok, reason = provider.available()
    assert ok is False
    assert reason


def test_probe_falls_back_to_builtin(monkeypatch, tmp_path):
    def boom(self):
        raise EngineUnavailable("no aria2")

    monkeypatch.setattr(
        aria2_mod.Aria2Downloader, "_ensure_daemon", boom)

    from core import downloader as dl_mod

    def fake_probe(self, cancel=None):
        self.filename = "file.bin"
        self.filepath = str(tmp_path / "file.bin")
        self.final_path = self.filepath
        self.total_size = 10
        self.probed = True
        return False

    monkeypatch.setattr(dl_mod.Downloader, "probe", fake_probe)
    downloader = aria2_mod.Aria2Downloader(
        "https://example.com/file.bin", str(tmp_path))
    downloader.probe()
    assert downloader._delegate is not None
    assert downloader.probed is True
    assert downloader.filename == "file.bin"
