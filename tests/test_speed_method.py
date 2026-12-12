"""测速方法学测试：本地 LibreSpeed 兼容服务，不访问真实网络。"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.net_quality import (
    ThroughputMeter, bufferbloat_grade, stability_cv, throughput_bins,
)
from core.speed_servers import from_base_url
from core.speed_test import SpeedTest


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    max_post = 8 * 1024 * 1024
    garbage_bytes = 2 * 1024 * 1024

    def log_message(self, *args):
        return

    def _send_body(self, body, status=200, content_type="application/octet-stream"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_GET(self):
        if self.path.startswith("/garbage.php"):
            self._send_body(b"x" * self.garbage_bytes)
        elif self.path.startswith("/getIP.php"):
            self._send_body(
                json.dumps({"ip": "127.0.0.1",
                            "processedString": "Local ISP"},
                           ensure_ascii=False).encode(),
                content_type="application/json")
        else:
            self._send_body(b"")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > self.max_post:
            # 模拟 PHP/nginx 的 POST 上限
            self._send_body(b"too large", status=413, content_type="text/plain")
            try:
                self.connection.close()
            except OSError:
                pass
            return
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
        self._send_body(b"")


@pytest.fixture
def speed_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        yield base
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(1.5)


def _tester(base, **config):
    server = from_base_url(base)
    assert server is not None
    return SpeedTest(server=server, config=config)


def test_download_uses_server_and_reports_quality(speed_server):
    tester = _tester(speed_server, data_cap_mb=100)
    live = []
    result = tester.download_speed_test(live.append, duration=1.2)
    assert result["success"] is True
    assert result["speed_mbps"] > 0
    assert result["unit"] == "Mbps"
    assert result["traffic_bytes"] > 0
    assert result["server"].startswith("127.0.0.1")
    assert result["stability"]["samples"] >= 0
    assert live and max(live) > 0


def test_upload_counts_bytes_without_waiting_for_each_response(speed_server):
    tester = _tester(speed_server, data_cap_mb=100)
    result = tester.upload_speed_test(duration=1.0)
    assert result["success"] is True
    assert result["uploaded_kb"] > 0
    assert result["speed_mbps"] > 0
    assert result["connections"] >= 1


@pytest.mark.parametrize("phase", ["download", "upload"])
def test_concurrent_streams_obey_budget(speed_server, monkeypatch, phase):
    tester = _tester(speed_server)
    budget = 512 * 1024 + 37
    monkeypatch.setattr(tester, "_phase_budget", lambda _phase: budget)
    result = getattr(tester, phase + "_speed_test")(duration=1.0)
    assert result["success"], result
    assert result["traffic_bytes"] == budget


def test_upload_downgrades_when_server_rejects_large_post(monkeypatch):
    monkeypatch.setattr(_Handler, "max_post", 512 * 1024)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        result = _tester(base, data_cap_mb=100).upload_speed_test(duration=1.0)
        assert result["success"] is True
        assert result["speed_mbps"] > 0
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(1.5)


def test_cancel_before_start_returns_cancelled(speed_server):
    tester = _tester(speed_server)
    tester.cancel()
    assert tester.download_speed_test(duration=0.5)["cancelled"] is True
    assert tester.upload_speed_test(duration=0.5)["cancelled"] is True


def test_smart_deadline_respects_bounds_and_budget():
    tester = _tester("http://127.0.0.1:9", data_cap_mb=300)

    class Meter:
        def __init__(self, rate):
            self.rate = rate

        def recent_mbps(self):
            return self.rate

    start = time.monotonic() - 2.0
    budget = 200 * 1024 * 1024
    # 100 Mbps → 理论 16.8s，被上限 12s 截断
    deadline = tester._smart_deadline(start, start + 12, budget, Meter(100), False)
    assert deadline == pytest.approx(start + 12)
    # 1000 Mbps → 理论 1.6s，被下限 4s 抬起
    deadline = tester._smart_deadline(start, start + 12, budget, Meter(1000), False)
    assert deadline == pytest.approx(start + 4)
    # 10 Mbps → 理论 168s，同样被上限截断
    deadline = tester._smart_deadline(start, start + 12, budget, Meter(10), False)
    assert deadline == pytest.approx(start + 12)


def test_bufferbloat_thresholds():
    assert bufferbloat_grade(0) == "A+"
    assert bufferbloat_grade(29.9) == "A+"
    assert bufferbloat_grade(30) == "A"
    assert bufferbloat_grade(59) == "A"
    assert bufferbloat_grade(60) == "B"
    assert bufferbloat_grade(100) == "C"
    assert bufferbloat_grade(400) == "F"
    assert bufferbloat_grade(None) == "unknown"


def test_stability_cv_grades():
    steady = stability_cv([100, 100.5, 99.5, 100.2, 99.8])
    assert steady["grade"] == "excellent"
    wobbly = stability_cv([50, 150, 40, 160, 60, 140])
    assert wobbly["grade"] == "poor"
    assert stability_cv([1, 2])["grade"] == "unknown"


def test_throughput_uses_si_megabits():
    meter = ThroughputMeter()
    for index in range(5):
        meter.add(index * 0.25, 250000)
    result = meter.result(window=1.0, ramp=0.0)
    # 250KB / 0.25s = 8 Mbps（1e6 进制）
    assert result["mbps"] == pytest.approx(8.0, abs=0.2)


def test_throughput_bins_skip_ramp():
    samples = [(index * 0.25, 125000, 1) for index in range(12)]
    bins = throughput_bins(samples, ramp=0.5)
    assert bins and all(value > 0 for value in bins)
    assert len(bins) == 10
