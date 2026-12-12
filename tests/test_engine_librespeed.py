"""LibreSpeed CLI 适配器：JSON 映射、单位归一与失败形状。"""

import json

from core.engines import librespeed as ls
from core.engines.proc import ProcResult


def _payload():
    return {
        "download": 123.4,
        "upload": 45.6,
        "ping": 12.3,
        "jitter": 1.5,
        "bytes_received": 10_000_000,
        "bytes_sent": 2_000_000,
        "server": {"id": 7, "name": "Test Server", "url": "https://t.example/"},
        "client": {"ip": "203.0.113.9"},
    }


def test_maps_cli_json_to_result_shape(monkeypatch):
    monkeypatch.setattr(ls, "find", lambda *_a, **_k: ("cli.exe", "system"))
    monkeypatch.setattr(
        ls, "run_capture",
        lambda *_a, **_k: ProcResult(
            0, json.dumps(_payload()), "", "ok", 1000.0))
    result = ls.LibrespeedEngine().run_full_test()
    assert result["download"]["success"] is True
    assert result["download"]["speed_mbps"] == 123.4
    assert result["download"]["unit"] == "Mbps"
    assert result["download"]["downloaded_kb"] > 0
    assert result["upload"]["speed_mbps"] == 45.6
    assert result["ping"]["p95"] == 15.3
    assert result["server"]["name"] == "Test Server"
    assert result["traffic_bytes"] == 12_000_000
    assert "success" not in result  # 顶层沿用内置测速的形状


def test_bytes_per_second_is_normalized(monkeypatch):
    payload = _payload()
    payload["download"] = 125_000_000  # 1 Gbps in bytes/s
    monkeypatch.setattr(ls, "find", lambda *_a, **_k: ("cli.exe", "system"))
    monkeypatch.setattr(
        ls, "run_capture",
        lambda *_a, **_k: ProcResult(
            0, json.dumps(payload), "", "ok", 1000.0))
    result = ls.LibrespeedEngine().run_full_test()
    assert result["download"]["speed_mbps"] == 1000.0


def test_cancel_returns_cancel_shape(monkeypatch):
    monkeypatch.setattr(ls, "find", lambda *_a, **_k: ("cli.exe", "system"))
    monkeypatch.setattr(
        ls, "run_capture",
        lambda *_a, **_k: ProcResult(-1, "", "", "cancelled", 10.0))
    result = ls.LibrespeedEngine().run_full_test()
    assert result == {"success": False, "cancelled": True}


def test_bad_json_returns_full_failure_shape(monkeypatch):
    monkeypatch.setattr(ls, "find", lambda *_a, **_k: ("cli.exe", "system"))
    monkeypatch.setattr(
        ls, "run_capture",
        lambda *_a, **_k: ProcResult(1, "not-json", "boom", "error", 10.0))
    result = ls.LibrespeedEngine().run_full_test()
    assert result["download"]["success"] is False
    assert result["ping"]["success"] is False
    assert result["bufferbloat"]["grade"] == "unknown"
    assert "error" in result
