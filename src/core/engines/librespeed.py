"""librespeed-cli 适配器：用成熟 CLI 的标准服务器池与口径测速。

取舍：外部 CLI 只给最终结果，没有 0.25s 实时采样，因此默认引擎仍是内置；
用户显式选择时才使用本引擎，页面会提示"无实时曲线"。
"""

import json
import threading
import time

from .locate import find, version_of
from .proc import run_capture
from .registry import Provider, register
from .types import SPEEDTEST, EngineInfo


def _load_json(text):
    """容忍 CLI 在 JSON 前后打印日志/警告。"""
    text = (text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        starts = [index for index in (text.find("{"), text.find("["))
                  if index >= 0]
        if not starts:
            raise
        return json.loads(text[min(starts):])


def _mbps(value):
    """统一成 Mbps；部分实现给的是 bytes/s。"""
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if number > 100000:  # 1Gbps 的 bytes/s 是 1.25e8；Mbps 不会这么大
        return number * 8 / 1e6
    return number


def _zero_result(message=""):
    ping = {
        "host": "", "method": "external-cli", "avg_latency": 0.0,
        "p50": 0.0, "p95": 0.0, "jitter_ms": 0.0, "loss_rate": 100.0,
        "min_latency": 0.0, "max_latency": 0.0, "samples": 0,
        "success": False,
    }
    if message:
        ping["error"] = message
    block = {
        "speed_bps": 0.0, "speed_kbps": 0.0, "speed_mbps": 0.0,
        "peak_mbps": 0.0, "traffic_bytes": 0, "duration_s": 0.0,
        "window_s": 0.0, "method": "external-cli", "unit": "Mbps",
        "stability": {"cv": 0.0, "grade": "unknown", "samples": 0},
        "loaded": {"direction": "", "p50": 0.0, "p95": 0.0,
                   "added_ms": 0.0, "samples": 0},
        "success": False,
    }
    return {
        "ping": ping, "latency_stats": dict(ping),
        "server": {"id": "", "name": "", "host": "", "kind": "librespeed",
                   "sponsor": "", "latency_ms": 0.0},
        "download": {**block, "sources": 0, "streams": 0,
                     "downloaded_kb": 0.0, "server": ""},
        "upload": {**block, "connections": 0, "uploaded_kb": 0.0,
                   "server": ""},
        "loaded_latency": {"idle_p50": 0.0, "down_p50": 0.0,
                           "down_p95": 0.0, "up_p50": 0.0, "up_p95": 0.0,
                           "added_down": 0.0, "added_up": 0.0},
        "bufferbloat": {"grade": "unknown", "added_ms": 0.0,
                        "direction": "down"},
        "stability": {"cv": 0.0, "grade": "unknown", "samples": 0},
        "traffic_bytes": 0, "unit": "Mbps",
        **({"error": message} if message else {}),
    }


class LibrespeedEngine:
    """与 SpeedTest 同形的外部测速引擎。"""

    def __init__(self, config=None):
        self.config = dict(config or {})
        self.server = None
        self._cancel = threading.Event()
        self.is_running = False

    def set_server(self, server):
        self.server = server

    def cancel(self):
        self._cancel.set()

    def is_cancelled(self):
        return self._cancel.is_set()

    def _server_arg(self):
        """librespeed-cli 的 --server 只接受它自己的数字 ID。

        自定义节点/Cloudflare 的 id 不是数字，交给 CLI 自动选点；
        否则传主机名会被 CLI 当成非法 ID 拒绝。
        """
        if self.server is not None:
            value = str(getattr(self.server, "id", "") or "")
            if value.isdigit():
                return value
        return str(self.config.get("server") or "") if str(
            self.config.get("server") or "").isdigit() else ""

    def run_full_test(self, progress_callback=None, status_callback=None,
                      live_callback=None, uplive_callback=None,
                      duration=None, upload_duration=None):
        exe, _origin = find("librespeed", "librespeed-cli.exe")
        if not exe:
            return _zero_result("未找到 librespeed-cli")

        def status(text):
            if status_callback:
                status_callback(text)

        def progress(value):
            if progress_callback:
                progress_callback(value)

        args = [exe, "--json"]
        server = self._server_arg()
        if server:
            args += ["--server", server]

        status("正在调用 LibreSpeed 标准测速...")
        progress(5)
        timeout = float(duration or 8) + float(upload_duration or 6) + 30
        started = time.monotonic()
        self.is_running = True
        try:
            result = run_capture(args, timeout=timeout, cancel=self._cancel)
        finally:
            self.is_running = False
        elapsed = max(0.1, time.monotonic() - started)

        if result.status == "cancelled" or self._cancel.is_set():
            return {"success": False, "cancelled": True}
        if not result.stdout.strip():
            detail = (result.stderr or "").strip()[-300:]
            return _zero_result(detail or "测速引擎没有返回结果")

        try:
            payload = _load_json(result.stdout)
        except ValueError:
            return _zero_result("无法解析测速结果")
        if isinstance(payload, list):
            payload = payload[-1] if payload else {}
        if not isinstance(payload, dict):
            return _zero_result("测速结果格式不正确")

        progress(100)
        status("测速完成！")
        return self._to_result(payload, elapsed)

    def _to_result(self, data, elapsed):
        download = _mbps(data.get("download") or data.get("download_speed"))
        upload = _mbps(data.get("upload") or data.get("upload_speed"))
        ping = float(data.get("ping") or 0)
        jitter = float(data.get("jitter") or 0)
        received = int(data.get("bytes_received") or 0)
        sent = int(data.get("bytes_sent") or 0)
        server = data.get("server") if isinstance(
            data.get("server"), dict) else {}
        client = data.get("client") if isinstance(
            data.get("client"), dict) else {}
        server_name = str(server.get("name") or server.get("url") or "")

        ping_block = {
            "host": server_name, "method": "external-cli",
            "avg_latency": round(ping, 1), "p50": round(ping, 1),
            "p95": round(ping + 2 * jitter, 1),
            "jitter_ms": round(jitter, 1), "loss_rate": 0.0,
            "min_latency": round(ping, 1), "max_latency": round(ping, 1),
            "samples": 1 if ping else 0, "success": ping > 0,
        }
        stability = {"cv": 0.0, "grade": "unknown", "samples": 0}
        loaded = {"direction": "down", "p50": 0.0, "p95": 0.0,
                  "added_ms": 0.0, "samples": 0}
        download_block = {
            "speed_bps": download * 1e6 / 8,
            "speed_kbps": round(download * 1000, 1),
            "speed_mbps": round(download, 1),
            "peak_mbps": round(download, 1),
            "sources": 1, "streams": 1,
            "downloaded_kb": round(received / 1024, 1),
            "traffic_bytes": received, "duration_s": round(elapsed, 1),
            "window_s": round(elapsed, 1), "method": "external-cli",
            "unit": "Mbps", "server": server_name,
            "stability": stability, "loaded": loaded,
            "success": download > 0,
        }
        upload_block = {
            "speed_bps": upload * 1e6 / 8,
            "speed_kbps": round(upload * 1000, 1),
            "speed_mbps": round(upload, 1),
            "peak_mbps": round(upload, 1),
            "connections": 1,
            "uploaded_kb": round(sent / 1024, 1),
            "traffic_bytes": sent, "duration_s": round(elapsed, 1),
            "window_s": round(elapsed, 1), "method": "external-cli",
            "unit": "Mbps", "server": server_name,
            "stability": stability,
            "loaded": {**loaded, "direction": "up"},
            "success": upload > 0,
        }
        return {
            "ping": ping_block,
            "latency_stats": dict(ping_block),
            "server": {
                "id": str(server.get("id", "")),
                "name": server_name,
                "host": str(server.get("url") or ""),
                "kind": "librespeed",
                "sponsor": str(server.get("sponsor") or ""),
                "latency_ms": round(ping, 1),
                "ip": str(client.get("ip") or ""),
            },
            "download": download_block,
            "upload": upload_block,
            "loaded_latency": {
                "idle_p50": round(ping, 1), "down_p50": 0.0,
                "down_p95": 0.0, "up_p50": 0.0, "up_p95": 0.0,
                "added_down": 0.0, "added_up": 0.0,
            },
            "bufferbloat": {"grade": "unknown", "added_ms": 0.0,
                            "direction": "down"},
            "stability": stability,
            "traffic_bytes": received + sent,
            "unit": "Mbps",
        }


class LibrespeedProvider(Provider):
    info = EngineInfo(
        id="librespeed", capability=SPEEDTEST, name="LibreSpeed CLI",
        origin="managed", license="LGPL-3.0-only",
        source_url="https://github.com/librespeed/speedtest-cli")

    def available(self):
        exe, origin = find("librespeed", "librespeed-cli.exe")
        if not exe:
            return False, "未安装"
        version = version_of(exe)
        self.info = EngineInfo(
            id="librespeed", capability=SPEEDTEST, name="LibreSpeed CLI",
            version=version, origin=origin, path=exe,
            license="LGPL-3.0-only",
            source_url="https://github.com/librespeed/speedtest-cli")
        return True, ""

    def create(self, config=None, **_kw):
        return LibrespeedEngine(config)


register(LibrespeedProvider())
