"""Ookla Speedtest CLI 适配器（仅使用用户已安装的版本）。

本程序不下载、不随包分发 Ookla CLI：其 EULA 明确禁止再分发。
"""

import os
import threading
import time
from pathlib import Path

from .librespeed import _load_json, _mbps, _zero_result
from .locate import find, version_of
from .proc import run_capture
from .registry import Provider, register
from .types import SPEEDTEST, EngineInfo


def _known_speedtest_paths():
    for root in (os.environ.get("ProgramFiles"),
                 os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")):
        if not root:
            continue
        path = Path(root) / "Ookla" / "Speedtest" / "speedtest.exe"
        if path.is_file():
            yield str(path)


class OoklaEngine:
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

    def run_full_test(self, progress_callback=None, status_callback=None,
                      live_callback=None, uplive_callback=None,
                      duration=None, upload_duration=None):
        exe, _origin = find("ookla", "speedtest.exe")
        if not exe:
            exe = next(_known_speedtest_paths(), None)
        if not exe:
            return _zero_result("未找到 Ookla speedtest.exe")
        args = [exe, "-f", "json", "-p", "no"]
        server = getattr(self.server, "id", None) if self.server else None
        if server is not None and str(server).isdigit():
            args += ["-s", str(server)]

        if status_callback:
            status_callback("正在调用 Ookla Speedtest...")
        if progress_callback:
            progress_callback(5)
        started = time.monotonic()
        self.is_running = True
        try:
            result = run_capture(
                args,
                timeout=float(duration or 8) + float(upload_duration or 6) + 40,
                cancel=self._cancel)
        finally:
            self.is_running = False
        elapsed = max(0.1, time.monotonic() - started)

        if result.status == "cancelled" or self._cancel.is_set():
            return {"success": False, "cancelled": True}
        try:
            data = _load_json(result.stdout)
        except ValueError:
            detail = (result.stderr or "").strip()[-300:]
            return _zero_result(detail or "无法解析 Ookla 结果")
        if progress_callback:
            progress_callback(100)
        if status_callback:
            status_callback("测速完成！")
        return self._to_result(data, elapsed)

    def _to_result(self, data, elapsed):
        ping_info = data.get("ping") or {}
        ping = float(ping_info.get("latency") or 0)
        jitter = float(ping_info.get("jitter") or 0)
        down_info = data.get("download") or {}
        up_info = data.get("upload") or {}
        download = _mbps(down_info.get("bandwidth"))
        upload = _mbps(up_info.get("bandwidth"))
        received = int(down_info.get("bytes") or 0)
        sent = int(up_info.get("bytes") or 0)
        server = data.get("server") or {}
        server_name = str(server.get("name") or server.get("host") or "")
        external_ip = str((data.get("interface") or {}).get("externalIp") or "")

        ping_block = {
            "host": server_name, "method": "external-cli",
            "avg_latency": round(ping, 1), "p50": round(ping, 1),
            "p95": round(ping + 2 * jitter, 1),
            "jitter_ms": round(jitter, 1), "loss_rate": 0.0,
            "min_latency": round(float(ping_info.get("low") or ping), 1),
            "max_latency": round(float(ping_info.get("high") or ping), 1),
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
            "peak_mbps": round(upload, 1), "connections": 1,
            "uploaded_kb": round(sent / 1024, 1),
            "traffic_bytes": sent, "duration_s": round(elapsed, 1),
            "window_s": round(elapsed, 1), "method": "external-cli",
            "unit": "Mbps", "server": server_name,
            "stability": stability,
            "loaded": {**loaded, "direction": "up"},
            "success": upload > 0,
        }
        return {
            "ping": ping_block, "latency_stats": dict(ping_block),
            "server": {
                "id": str(server.get("id", "")), "name": server_name,
                "host": str(server.get("host") or ""), "kind": "ookla",
                "sponsor": str(data.get("isp") or ""),
                "latency_ms": round(ping, 1), "ip": external_ip,
            },
            "download": download_block, "upload": upload_block,
            "loaded_latency": {
                "idle_p50": round(ping, 1), "down_p50": 0.0,
                "down_p95": 0.0, "up_p50": 0.0, "up_p95": 0.0,
                "added_down": 0.0, "added_up": 0.0,
            },
            "bufferbloat": {"grade": "unknown", "added_ms": 0.0,
                            "direction": "down"},
            "stability": stability,
            "traffic_bytes": received + sent, "unit": "Mbps",
        }


class OoklaProvider(Provider):
    info = EngineInfo(
        id="ookla", capability=SPEEDTEST, name="Ookla Speedtest",
        origin="system", license="Ookla EULA（不可再分发）",
        source_url="https://www.speedtest.net/apps/cli")

    def available(self):
        exe, origin = find("ookla", "speedtest.exe")
        if not exe:
            for known in _known_speedtest_paths():
                exe, origin = known, "system"
                break
        if not exe:
            return False, "未安装（需用户自行安装）"
        version = version_of(exe)
        self.info = EngineInfo(
            id="ookla", capability=SPEEDTEST, name="Ookla Speedtest",
            version=version, origin=origin,
            path=exe, license="Ookla EULA（不可再分发）",
            source_url="https://www.speedtest.net/apps/cli")
        return True, ""

    def create(self, config=None, **_kw):
        return OoklaEngine(config)


register(OoklaProvider())
