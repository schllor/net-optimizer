"""下载器集成测试：本地限速 HTTP 服务（支持/不支持 Range）。

覆盖：并发分块正确性与提速、无 Range 回退单流、取消后续传、源轮询。
所有请求走 127.0.0.1，测试内临时放行回环地址。
"""

import hashlib
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import core.downloader as downloader
from core.downloader import Downloader

FILE_SIZE = 8 * 1024 * 1024
RATE = 2 * 1024 * 1024          # 单连接限速 2MB/s
SINGLE_EST = FILE_SIZE / RATE   # 单连接理论耗时约 4s


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    data = b""
    rate = 0
    allow_range = True
    include_length = True
    etag = ""
    chunk = 32 * 1024
    lock = threading.Lock()
    state = None

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.send_response(200)
        if self.include_length:
            self.send_header("Content-Length", str(len(self.data)))
        if self.etag:
            self.send_header("ETag", self.etag)
        self.send_header("Accept-Ranges",
                         "bytes" if self.allow_range else "none")
        self.end_headers()

    def do_GET(self):
        total = len(self.data)
        start, end, partial = 0, total - 1, False
        rng = self.headers.get("Range") or ""
        if self.allow_range and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else 0
            end = min(int(b) if b else total - 1, total - 1)
            partial = start <= end
            if not partial:
                start, end = 0, total - 1
        body = self.data[start:end + 1]

        if partial:
            self.send_response(206)
            self.send_header("Content-Range",
                             f"bytes {start}-{end}/{total}")
        else:
            self.send_response(200)
        if self.include_length:
            self.send_header("Content-Length", str(len(body)))
        else:
            self.send_header("Connection", "close")
            self.close_connection = True
        if self.etag:
            self.send_header("ETag", self.etag)
        self.send_header("Accept-Ranges",
                         "bytes" if self.allow_range else "none")
        self.end_headers()

        with self.lock:
            self.state["active"] += 1
            self.state["peak"] = max(self.state["peak"], self.state["active"])
            self.state["gets"] += 1
        try:
            delay = self.chunk / self.rate if self.rate else 0
            for off in range(0, len(body), self.chunk):
                self.wfile.write(body[off:off + self.chunk])
                self.wfile.flush()
                if delay:
                    time.sleep(delay)
        except (BrokenPipeError, ConnectionResetError,
                ConnectionAbortedError, OSError):
            pass
        finally:
            with self.lock:
                self.state["active"] -= 1


def _start_server(data, rate=0, allow_range=True, include_length=True, validator=True):
    state = {"active": 0, "peak": 0, "gets": 0, "lock": threading.Lock()}
    handler = type("Handler", (_Handler,), {
        "data": data,
        "rate": rate,
        "allow_range": allow_range,
        "include_length": include_length,
        "etag": '"' + hashlib.sha256(data).hexdigest() + '"' if validator else "",
        "lock": state["lock"],
        "state": state,
    })
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/file.bin"
    return srv, state, url


@pytest.fixture
def net_env(monkeypatch):
    # 回环地址在测试内视为公网；清掉可能存在的系统代理配置
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setattr(downloader, "_OPENER", None)
    monkeypatch.setattr(downloader, "is_private_host", lambda host: False)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def test_parallel_download_is_faster_and_correct(tmp_path, net_env):
    data = random.Random(20261101).randbytes(FILE_SIZE)
    srv, state, url = _start_server(data, rate=RATE)
    try:
        d = Downloader(url, str(tmp_path), max_workers=4)
        t0 = time.monotonic()
        d.start(timeout=60)
        elapsed = time.monotonic() - t0
    finally:
        srv.shutdown()
        srv.server_close()

    assert d.completed, d.error
    assert d.done_bytes == FILE_SIZE
    assert _sha256_file(d.filepath) == hashlib.sha256(data).hexdigest()
    assert state["peak"] >= 4, f"峰值并发只有 {state['peak']}"
    # 4 路并发应在单连接理论耗时的一半左右完成
    assert elapsed < SINGLE_EST * 0.7, f"耗时 {elapsed:.2f}s 未达提速预期"


def test_no_range_server_falls_back_to_single_stream(tmp_path, net_env):
    data = random.Random(7).randbytes(3 * 1024 * 1024)
    srv, _state, url = _start_server(data, rate=RATE, allow_range=False)
    try:
        d = Downloader(url, str(tmp_path), max_workers=8)
        d.start(timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()

    assert d.completed, d.error
    assert d._single_mode is True
    assert _sha256_file(d.filepath) == hashlib.sha256(data).hexdigest()


def test_cancel_then_resume(tmp_path, net_env):
    data = random.Random(99).randbytes(FILE_SIZE)
    rate = 1024 * 1024
    srv, _state, url = _start_server(data, rate=rate)
    try:
        d = Downloader(url, str(tmp_path), max_workers=4)
        th = threading.Thread(target=d.start, kwargs={"timeout": 60}, daemon=True)
        th.start()

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and d.done_bytes < FILE_SIZE // 4:
            time.sleep(0.03)
        assert d.done_bytes > 0, "下载未开始"
        d.cancel()
        th.join(20)
        assert not th.is_alive()
        assert not d.completed
        assert os.path.exists(d.filepath + ".netmeta.json")

        d2 = Downloader(url, str(tmp_path), max_workers=4)
        d2.start(timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()

    assert d2.completed, d2.error
    assert d2.resumed is True
    assert d2.filepath == d.filepath.removesuffix(".part")
    assert _sha256_file(d2.filepath) == hashlib.sha256(data).hexdigest()


def test_pick_source_skips_dead_and_cooling():
    d = Downloader("https://example.com/f.zip", ".", max_workers=4)
    d._sources = ["a", "b", "c"]
    d._source_bad = [False, True, False]
    d._source_cool = [0.0, 0.0, time.monotonic() + 30]
    assert d._pick_source_locked() == 0
    assert d._pick_source_locked() == 0

    d._source_cool[0] = time.monotonic() + 30
    assert d._pick_source_locked() == -1
    assert d._has_usable_source_locked() is False
    assert d._all_sources_dead_locked() is False  # 只是冷却，不是永久失效


@pytest.mark.parametrize("size", [0, 2 * 1024 * 1024])
def test_unknown_length_waits_for_eof(tmp_path, net_env, size):
    data = random.Random(14).randbytes(size)
    srv, _, url = _start_server(data, rate=RATE, allow_range=False, include_length=False)
    try:
        d = Downloader(url, str(tmp_path))
        d.start(timeout=10)
        assert d.completed, d.error
        assert open(d.filepath, "rb").read() == data
        assert not any(t.is_alive() for t in d._threads)
        assert not d.filepath.endswith(".part")
    finally:
        srv.shutdown()
        srv.server_close()


def test_same_size_existing_file_is_preserved(tmp_path, net_env):
    target = tmp_path / "file.bin"
    target.write_bytes(b"OLD!")
    srv, _, url = _start_server(b"NEW!")
    try:
        d = Downloader(url, str(tmp_path))
        d.start(timeout=5)
        assert d.completed, d.error
        assert target.read_bytes() == b"OLD!"
        assert open(d.filepath, "rb").read() == b"NEW!"
        assert d.filepath != str(target)
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("changed,validator", [(True, True), (False, False)])
def test_resume_restarts_if_version_changed_or_unverifiable(tmp_path, net_env, changed, validator):
    data = b"A" * (2 * 1024 * 1024)
    srv, _, url = _start_server(data, validator=validator)
    try:
        first = Downloader(url, str(tmp_path))
        first.probe()
        first.state_path = first.filepath + ".netmeta.json"
        with open(first.filepath, "wb") as f:
            f.write(data)
        first._init_segments()
        first._segs[0].pos += 32768
        first._save_state()
        new_data = b"B" * len(data) if changed else data
        srv.RequestHandlerClass.data = new_data
        if changed:
            srv.RequestHandlerClass.etag = '"changed"'
        second = Downloader(url, str(tmp_path))
        second.start(timeout=5)
        assert second.completed, second.error
        assert not second.resumed
        assert open(second.filepath, "rb").read() == new_data
    finally:
        srv.shutdown()
        srv.server_close()


def test_publish_preserves_file_created_during_download(tmp_path, net_env, monkeypatch):
    srv, _, url = _start_server(b"download")
    original = Downloader._finish_check

    def race(self):
        (tmp_path / "file.bin").write_bytes(b"another program")
        original(self)

    monkeypatch.setattr(Downloader, "_finish_check", race)
    try:
        d = Downloader(url, str(tmp_path))
        d.start(timeout=5)
        assert d.completed, d.error
        assert (tmp_path / "file.bin").read_bytes() == b"another program"
        assert open(d.filepath, "rb").read() == b"download"
    finally:
        srv.shutdown()
        srv.server_close()


def test_remote_change_during_transfer_never_publishes(tmp_path, net_env, monkeypatch):
    srv, _, url = _start_server(b"original")
    d = Downloader(url, str(tmp_path))
    probe = d._head_probe

    def change_after_probe(cancel=None):
        info = probe(cancel)
        srv.RequestHandlerClass.etag = '"new-version"'
        return info

    monkeypatch.setattr(d, "_head_probe", change_after_probe)
    try:
        d.start(timeout=5)
        assert not d.completed
        assert "已更新" in d.error
        assert not (tmp_path / "file.bin").exists()
    finally:
        srv.shutdown()
        srv.server_close()


def test_short_disk_write_does_not_advance_progress(tmp_path, monkeypatch):
    import io

    class Response(io.BytesIO):
        status = 206
        headers = {"Content-Range": "bytes 0-3/4"}

    class ShortFile(io.BytesIO):
        def write(self, data):
            return super().write(data[:1])

    d = Downloader("https://example.com/f", str(tmp_path))
    d.total_size = 4
    d.supports_range = True
    d._init_segments()
    monkeypatch.setattr(downloader, "open_url", lambda *args: Response(b"data"))
    with pytest.raises(OSError, match="写入不完整"):
        d._download_range(ShortFile(), d._segs[0], 0, d.url, 0, 3)
    assert d._segs[0].pos == 0


def test_pause_eof_is_not_success_for_unknown_length(tmp_path, monkeypatch):
    d = Downloader("https://example.com/f", str(tmp_path))
    d._init_segments()

    class Response:
        headers = {}
        reads = 0

        def read(self, _n):
            self.reads += 1
            if self.reads == 1:
                return b"first chunk"
            d.pause()
            return b""

        def close(self):
            pass

    monkeypatch.setattr(downloader, "open_url", lambda *args: Response())
    with open(tmp_path / "partial", "w+b") as f:
        d._stream_body(f, d._segs[0], 0)
    assert d.is_paused()
    assert not d._stream_done
    assert not d.completed


def test_lane_snapshot_exposes_real_segments():
    d = Downloader("https://example.com/f.zip", ".", max_workers=4)
    d.total_size = 8 * 1024 * 1024
    d.supports_range = True
    d._init_segments()
    d._segs[0].pos += 1024
    segments, total = d.lane_snapshot(16)
    assert total == d.total_size
    assert segments
    assert [item[0] for item in segments] == sorted(
        item[0] for item in segments)
    for start, pos, end in segments:
        assert 0 <= start <= pos <= end <= total


def test_pause_longer_than_idle_timeout_is_not_aborted(
        tmp_path, net_env, monkeypatch):
    """用户暂停不应被停滞看门狗误判为失败。"""
    monkeypatch.setattr(downloader, "IDLE_TIMEOUT", 0.4)
    data = random.Random(321).randbytes(FILE_SIZE)
    srv, _state, url = _start_server(data, rate=RATE)
    try:
        d = Downloader(url, str(tmp_path), max_workers=4)
        th = threading.Thread(target=d.start, kwargs={"timeout": 60},
                              daemon=True)
        th.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and d.done_bytes <= 0:
            time.sleep(0.03)
        assert d.done_bytes > 0
        d.pause()
        time.sleep(0.9)          # 超过 monkeypatch 的 IDLE_TIMEOUT
        assert d.error is None, d.error
        assert d.is_cancelled() is False
        d.resume()
        th.join(60)
        assert not th.is_alive()
    finally:
        srv.shutdown()
        srv.server_close()

    assert d.completed, d.error
    assert _sha256_file(d.filepath) == hashlib.sha256(data).hexdigest()


def test_missing_target_file_does_not_trust_stale_resume(tmp_path, net_env):
    size = 6 * 1024 * 1024
    rate = 1024 * 1024
    data = random.Random(654).randbytes(size)
    srv, _state, url = _start_server(data, rate=rate)
    try:
        d = Downloader(url, str(tmp_path), max_workers=4)
        th = threading.Thread(target=d.start, kwargs={"timeout": 60},
                              daemon=True)
        th.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and d.done_bytes < size // 4:
            time.sleep(0.03)
        assert d.done_bytes > 0
        d.cancel()
        th.join(20)
        assert os.path.exists(d.filepath + ".netmeta.json")
        os.remove(d.filepath)

        d2 = Downloader(url, str(tmp_path), max_workers=4)
        d2.start(timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()

    assert d2.completed, d2.error
    assert d2.resumed is False
    assert _sha256_file(d2.filepath) == hashlib.sha256(data).hexdigest()


def test_initial_count_uses_configured_connections():
    d = Downloader("https://example.com/f.zip", ".", max_workers=8)
    d.total_size = 20 * 1024 * 1024
    d.supports_range = True
    d._init_segments()
    assert len(d._segs) == 8

    small = Downloader("https://example.com/f.zip", ".", max_workers=8)
    small.total_size = 3 * 1024 * 1024
    small.supports_range = True
    small._init_segments()
    assert len(small._segs) == 3


def _bare_downloader(url="https://example.com/f.zip", max_conn=8):
    d = Downloader.__new__(Downloader)
    d.url = url
    d.orig_url = url
    d.max_conn = max_conn
    d.max_workers = max_conn
    d._lock = threading.RLock()
    d._mirror_lock = threading.Lock()
    d._wake = threading.Event()
    d._fallback = threading.Event()
    d._cancel = threading.Event()
    d._pause = threading.Event()
    d._pause.set()
    d._sources = [url]
    d._source_bad = [False]
    d._source_cool = [0.0]
    d._source_speed = [1.0]
    d._source_pick = [0]
    d._source_rr = 0
    d._segs = []
    d._live = {}
    d._threads = []
    d._resps = {}
    d._single_mode = False
    d._mirror_pending = False
    d._mirror_decided = False
    d._mirror_started = 0.0
    d._mirror_results = None
    d.mirror_used = False
    d.mirror_source = None
    d.total_size = 0
    return d


def test_weighted_source_pick_favors_fast_mirror():
    d = _bare_downloader()
    d._sources = ["slow", "fast", "dead", "cool"]
    d._source_bad = [False, False, True, False]
    d._source_cool = [0.0, 0.0, 0.0, time.monotonic() + 30]
    d._source_speed = [1.0, 100.0, 1000.0, 1000.0]
    d._source_pick = [0, 0, 0, 0]
    picks = [d._pick_source_locked() for _ in range(10)]
    assert set(picks) <= {0, 1}
    assert picks.count(1) > picks.count(0)


def test_mirror_merge_only_when_primary_is_slow():
    from core.mirror import Source

    size = 10 * 1024 * 1024
    source = Source("https://mirror.example/f.zip", True, size, 8 * 1024 * 1024)

    slow = _bare_downloader()
    slow.total_size = size
    slow._mirror_pending = True
    slow._mirror_started = time.monotonic() - 10
    slow._mirror_results = [source]
    slow._maybe_decide_mirrors(time.monotonic(), 100 * 1024)
    assert "https://mirror.example/f.zip" in slow._sources
    assert slow.mirror_used is True

    fast = _bare_downloader()
    fast.total_size = size
    fast._mirror_pending = True
    fast._mirror_started = time.monotonic() - 10
    fast._mirror_results = [source]
    fast._maybe_decide_mirrors(time.monotonic(), 5 * 1024 * 1024)
    assert fast._sources == [fast.url]
    assert fast.mirror_used is False


def test_cancel_during_probe_returns_quickly():
    d = _bare_downloader()
    started = threading.Event()

    def slow_head(cancel=None):
        started.set()
        d._cancel.wait(5)
        raise downloader._Cancelled()

    d._head_probe = slow_head
    th = threading.Thread(target=d.start, daemon=True)
    th.start()
    assert started.wait(2)
    t0 = time.monotonic()
    d.cancel()
    th.join(3)
    assert not th.is_alive()
    assert time.monotonic() - t0 < 1.5


def test_configured_connection_count_is_used_from_start(tmp_path, net_env):
    size = 16 * 1024 * 1024
    data = random.Random(20261102).randbytes(size)
    srv, state, url = _start_server(data, rate=RATE)
    try:
        d = Downloader(url, str(tmp_path), max_workers=8)
        d.start(timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()

    assert d.completed, d.error
    assert state["peak"] >= 8, f"峰值并发只有 {state['peak']}"
    assert _sha256_file(d.filepath) == hashlib.sha256(data).hexdigest()


def test_effective_conn_limit_caps_new_workers():
    d = _bare_downloader(max_conn=8)
    d.total_size = 8 * 1024 * 1024
    d.supports_range = True
    d._init_segments()
    d._conn_limit = 2
    gate = threading.Event()
    d._worker = lambda _idx: gate.wait(0.5)
    d._spawn_pending()
    try:
        assert len(d._live) == 2
    finally:
        gate.set()
        d._cancel.set()
        d._wake.set()
        for t in list(d._threads):
            t.join(1)


def test_stalled_download_lowers_effective_connections(tmp_path, net_env,
                                                      monkeypatch):
    """长时间 0 字节时应主动降并发重试，而不是一直挂着 8 条死连接。"""
    monkeypatch.setattr(downloader, "STALL_BACKOFF", 0.05)
    monkeypatch.setattr(downloader, "RECOVER_INTERVAL", 99.0)
    monkeypatch.setattr(downloader, "IDLE_TIMEOUT", 30.0)

    d = Downloader("https://example.com/f.zip", str(tmp_path), max_workers=8)
    path = tmp_path / "f.zip"
    path.write_bytes(b"")
    d.filepath = str(path)
    d.total_size = 8 * 1024 * 1024
    d.supports_range = True
    d.probed = True
    d._resolve_sources = lambda: False
    d._spawn_pending = lambda: None
    d._live = {0: object()}       # 假装还有一条卡死的连接
    th = threading.Thread(target=d.start, daemon=True)
    th.start()
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and d.backoff_count < 2:
            time.sleep(0.02)
        assert d.backoff_count >= 2
        assert d.conn_limit <= 4
    finally:
        d.cancel()
        th.join(3)
