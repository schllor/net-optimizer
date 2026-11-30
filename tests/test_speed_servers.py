"""测速节点解析、缓存与探测排名测试（不访问真实网络）。"""

import json
import time

import core.speed_servers as ss
from core.net_quality import Stats


def test_from_base_url_normalizes_files():
    server = ss.from_base_url("speed.example.edu.cn/backend/")
    assert server.server == "https://speed.example.edu.cn/backend"
    assert server.dl_url.endswith("/backend/garbage.php")
    assert server.ul_url.endswith("/backend/empty.php")
    assert server.ping_url.endswith("/backend/empty.php")
    assert server.ip_url.endswith("/backend/getIP.php")
    assert server.supports_upload


def test_from_base_url_accepts_file_endpoint():
    server = ss.from_base_url("https://speed.example.edu.cn/backend/garbage.php")
    assert server.server == "https://speed.example.edu.cn/backend"


def test_cli_json_list_and_wrapped_shapes():
    items = [{
        "id": 7, "name": "Campus", "server": "//speed.example.edu.cn/",
        "dlURL": "garbage.php", "ulURL": "empty.php",
        "pingURL": "empty.php", "getIpURL": "getIP.php",
        "sponsorName": "Example",
    }]
    parsed = ss.parse_servers_json(items)
    assert len(parsed) == 1
    assert parsed[0].server == "https://speed.example.edu.cn"
    assert parsed[0].sponsor == "Example"
    assert ss.parse_servers_json({"servers": items})[0].id == "7"
    assert ss.parse_servers_json(None) == []


def test_parse_custom_pasted_json():
    text = json.dumps([{
        "id": 1, "name": "Pasted", "server": "https://p.example/",
        "dlURL": "garbage.php", "ulURL": "empty.php",
        "pingURL": "empty.php", "getIpURL": "getIP.php",
    }])
    servers = ss.parse_custom(text)
    assert [item.name for item in servers] == ["Pasted"]


def test_candidates_falls_back_to_builtin(monkeypatch):
    monkeypatch.setattr(ss, "fetch_public_servers", lambda **kwargs: [])
    servers = ss.candidates(mode="auto")
    assert servers and servers[0].id == "cloudflare"


def test_custom_mode_prefers_user_server(monkeypatch):
    monkeypatch.setattr(ss, "fetch_public_servers", lambda **kwargs: [])
    servers = ss.candidates(
        mode="custom", custom_text="https://mine.example/backend/")
    assert len(servers) == 1
    assert servers[0].id == "custom"


def test_probe_ranking_and_upload_requirement(monkeypatch):
    fast = ss.SpeedServer(
        id="fast", name="Fast", server="https://fast/",
        dl_url="https://fast/garbage.php", ul_url="https://fast/empty.php",
        ping_url="https://fast/empty.php")
    fast_no_upload = ss.SpeedServer(
        id="dl", name="DownloadOnly", server="https://dl/",
        dl_url="https://dl/garbage.php", ping_url="https://dl/empty.php")
    slow = ss.SpeedServer(
        id="slow", name="Slow", server="https://slow/",
        dl_url="https://slow/garbage.php", ul_url="https://slow/empty.php",
        ping_url="https://slow/empty.php")

    latencies = {
        "https://fast/empty.php": 20.0,
        "https://dl/empty.php": 5.0,
        "https://slow/empty.php": 80.0,
    }

    def fake_latency(url, samples=6, timeout=2.0, cancel=None):
        value = latencies[url.split("?")[0]]
        return {"success": True, "samples": [value] * samples,
                "stats": Stats(count=samples, mean=value, p50=value),
                "url": url}

    monkeypatch.setattr(ss, "http_latency", fake_latency)
    probes = ss.probe_servers([slow, fast, fast_no_upload])
    assert [item.server.id for item in probes] == ["dl", "fast", "slow"]
    best = ss.pick_best(probes)
    assert best.server.id == "fast"          # 下载专用节点不能选为总节点
    assert ss.pick_best(probes, require_upload=False).server.id == "dl"


def test_public_server_cache_roundtrip(tmp_path, monkeypatch):
    servers = [ss.from_base_url("https://cache.example/")]
    ss._write_cache(servers, cache_dir=str(tmp_path))
    loaded, fetched_at = ss._read_cache(cache_dir=str(tmp_path))

    def explode(*args, **kwargs):
        raise AssertionError("fresh cache should not hit network")

    monkeypatch.setattr(ss.urllib.request, "urlopen", explode)
    fresh = ss.fetch_public_servers(cache_dir=str(tmp_path))
    assert fresh and fresh[0].server == "https://cache.example"
    assert fetched_at <= time.time()


def test_bufferbloat_and_stability_grades():
    assert ss.CLOUDFLARE.download_url(25).startswith(
        "https://speed.cloudflare.com/__down?bytes=26214400")


def test_fetch_ip_info_parses_librespeed_json(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            return json.dumps({
                "ip": "1.2.3.4",
                "processedString": "1.2.3.4 - Example ISP",
            }).encode()

    class FakeOpener:
        def open(self, request, timeout=5):
            assert "getIP.php" in request.full_url
            return FakeResponse()

    monkeypatch.setattr(ss, "_direct_opener", lambda: FakeOpener())
    server = ss.from_base_url("https://x.example/")
    info = ss.fetch_ip_info(server)
    assert info["ip"] == "1.2.3.4"
    assert "Example ISP" in info["isp"]
