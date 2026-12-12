"""Ookla 结果映射：bandwidth 是 bytes/s，需要归一成 Mbps。"""

from core.engines.ookla import OoklaEngine


def test_ookla_maps_bandwidth_and_latency():
    data = {
        "ping": {"latency": 10.0, "jitter": 1.0, "low": 8.0, "high": 14.0},
        "download": {"bandwidth": 125_000_000, "bytes": 1_000_000},
        "upload": {"bandwidth": 12_500_000, "bytes": 500_000},
        "server": {"id": 42, "name": "Test", "host": "speed.example"},
        "interface": {"externalIp": "203.0.113.7"},
        "isp": "Example ISP",
    }
    result = OoklaEngine()._to_result(data, 12.0)
    assert result["download"]["speed_mbps"] == 1000.0
    assert result["upload"]["speed_mbps"] == 100.0
    assert result["ping"]["p95"] == 12.0
    assert result["ping"]["jitter_ms"] == 1.0
    assert result["server"]["name"] == "Test"
    assert result["server"]["ip"] == "203.0.113.7"
    assert result["traffic_bytes"] == 1_500_000
    assert result["download"]["success"] is True
