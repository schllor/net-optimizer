"""
网速测试模块 - 测试网络延迟、下载与上传速度，并给出满载延迟/缓冲膨胀。

测速方法（v2.3，对齐 LibreSpeed / Cloudflare 的公开做法）：
  1. 延迟：优先用所选测速节点的 HTTP 首字节时间（keep-alive，连接复用），
     输出 P50/P95、RFC3550 抖动与丢包率；失败才回退 ICMP ping。
  2. 下载：多流并发（4 路起，按时间自适应补到 8 路），LibreSpeed 走
     garbage.php 的不可压缩随机数据；用「跳过慢启动后的最大 3 秒窗口」
     计算吞吐，而不是总字节 ÷ 最慢流耗时。
  3. 上传：多流 keep-alive POST，分片大小按实测速率自适应（256KB–4MB），
     请求体写完即计数，不再等响应，避免高 RTT 链路被严重低估。
  4. 满载延迟：下载/上传压满时持续采样，按 Waveform 口径给 bufferbloat 评级。
  5. 流量：按实测速率智能决定时长（4–12 秒），并遵守总流量预算；全程可取消。
"""

import http.client
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import concurrent.futures

from .net_quality import (
    ThroughputMeter, bufferbloat_grade, http_connection, http_latency,
    icmp_latency, loaded_latency_probe, parse_ping_times, stability_cv,
    throughput_bins,
)
from .speed_servers import CLOUDFLARE, MIRROR_URLS

# 兼容旧导入：parse_ping_times 已统一到 net_quality
__all__ = ["SpeedTest", "parse_ping_times", "TEST_URLS"]

# 内置下载兜底（节点下载失败时的第二、第三来源）
TEST_URLS = [
    "https://speed.cloudflare.com/__down?bytes=20000000",
    "https://speed.cloudflare.com/__down?bytes=10000000",
    *MIRROR_URLS,
]
DOWNLOAD_FAIL_HINT = (
    "无法连接到下载测速服务器。请检查：是否开启了代理/VPN、安全软件是否拦截了测速、"
    "或当前网络对境外及下载站点受限（可更换测速节点后重试）。"
)
UPLOAD_FAIL_HINT = (
    "无法连接到上传测速服务器。可在设置中选择支持上传的测速节点后重试。"
)

DL_DURATION = 8.0                 # 下载测速默认上限（秒）
DL_STREAMS = 4                    # 起始并发连接数
DL_MAX_STREAMS = 8                # 自适应增加后的上限
DL_GROWTH_STEPS = (3.0, 5.0)      # 到这两个时间点各补 2 路连接
DL_SOURCE_CAP = 100 * 1024 * 1024  # 单次请求最多读取 100MB
DL_WINDOW = 3.0                   # 稳定窗口长度
DL_RAMP = 1.0                     # 跳过开头的 TCP 慢启动

UL_DURATION = 6.0                 # 上传测速默认上限（秒）
UL_STREAMS = 4                    # 并行上传连接数
UL_MIN_POST = 256 * 1024          # 自适应分片下限
UL_MAX_POST = 4 * 1024 * 1024     # 自适应分片上限
UL_TOTAL_CAP = 256 * 1024 * 1024  # 单连接总发送上限，防止无限流量

MIN_DURATION = 4.0                # 智能时长的下限
MAX_DURATION = 12.0               # 智能时长的上限
CHUNK_BYTES = 64 * 1024
LIVE_INTERVAL = 0.25

LATENCY_TARGETS = [
    ("www.baidu.com", "https://www.baidu.com/"),
    ("speed.cloudflare.com", "https://speed.cloudflare.com/__down?bytes=1000"),
]

DEFAULT_CONFIG = {
    "data_cap_mb": 300,       # 单次测速总流量预算（下载约 65%、上传约 35%）
    "ignore_proxy": True,     # 下载不走系统代理，避免 VPN/代理污染结果
    "fetch_ip": False,        # 是否读取出口 IP/运营商（Worker 打开）
    "min_duration": MIN_DURATION,
    "max_duration": MAX_DURATION,
}


def _clamp(value, low, high):
    return max(low, min(high, value))


class _TrafficBudget:
    """各连接在读写前预留额度，避免同时看到相同的剩余字节数。"""

    def __init__(self, limit):
        self.remaining = int(limit)
        self._lock = threading.Lock()

    def take(self, requested):
        with self._lock:
            amount = min(max(0, int(requested)), self.remaining)
            self.remaining -= amount
            return amount

    def refund(self, amount):
        with self._lock:
            self.remaining += max(0, amount)


class SpeedTest:
    """网速测试器 - 测试延迟、下载、上传与满载延迟。

    ``server`` 为 ``core.speed_servers.SpeedServer``；不传时使用 Cloudflare。
    节点探测/自动选择在 UI 层的 Worker 里完成，核心层保持离线可测。
    """

    def __init__(self, server=None, config=None):
        self.server = server or CLOUDFLARE
        self.config = dict(DEFAULT_CONFIG)
        self.config.update(config or {})
        self.is_running = False
        self._cancel = threading.Event()
        self._phase_stop = threading.Event()
        self._idle_p50 = None
        self._ip_info = {}
        self._opener = None
        self._dl_urls = []
        self._conn_lock = threading.Lock()
        self._upload_conns = set()
        self._dl_responses = set()

    def _close_open_streams(self):
        """阶段结束后主动关闭仍在阻塞读写的连接，避免线程回收拖长测速。"""
        with self._conn_lock:
            uploads = list(self._upload_conns)
            responses = list(self._dl_responses)
            self._upload_conns.clear()
            self._dl_responses.clear()
        for conn in uploads:
            try:
                conn.close()
            except OSError:
                pass
        for response in responses:
            try:
                response.close()
            except Exception:  # noqa: BLE001 - 对端已断开时 close 可能抛错
                pass

    def _register_conn(self, conn):
        with self._conn_lock:
            self._upload_conns.add(conn)

    def _drop_conn(self, conn):
        with self._conn_lock:
            self._upload_conns.discard(conn)

    def _close_conn(self, conn):
        self._drop_conn(conn)
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    def set_server(self, server):
        if server is not None:
            self.server = server

    def cancel(self):
        """请求取消当前测速：各阶段会在下一个检查点尽快退出。"""
        self._cancel.set()
        self._phase_stop.set()

    def is_cancelled(self):
        return self._cancel.is_set()

    # ---------------- 节点与地址 ----------------
    def _ping_url(self):
        target = self.server.ping_target() if self.server else ""
        return target or LATENCY_TARGETS[0][1]

    def _download_urls(self):
        urls = []
        if self.server is not None:
            try:
                primary = self.server.download_url(100)
            except Exception:  # noqa: BLE001 - 节点字段异常时走兜底
                primary = ""
            if primary:
                urls.append(primary)
        for url in TEST_URLS:
            if url not in urls:
                urls.append(url)
        return urls

    def _upload_url(self):
        if self.server is not None and self.server.supports_upload:
            return self.server.upload_target()
        return ""

    def _http_opener(self):
        if not self.config.get("ignore_proxy", True):
            return urllib.request.urlopen
        if self._opener is None:
            self._opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({})).open
        return self._opener

    # ---------------- 延迟测试（HTTP TTFB，ping 兜底） ----------------
    def latency_test(self, cancel=None):
        """测量网络延迟：优先 HTTP 首字节时间，返回 P50/P95/抖动/丢包。"""
        cancel = cancel or self._cancel
        errors = []
        targets = []
        if self.server is not None and self.server.ping_url:
            targets.append((self.server.name or "测速节点",
                            self.server.ping_target()))
        targets.extend(LATENCY_TARGETS)
        seen = set()
        for host, url in targets:
            if url in seen:
                continue
            seen.add(url)
            if cancel.is_set():
                break
            try:
                res = http_latency(url, samples=6, timeout=2.0, cancel=cancel)
            except Exception as e:  # noqa: BLE001 - 单个目标失败继续下一个
                errors.append(f"{host}: {e}")
                continue
            stats = res["stats"]
            if res["success"] and stats.count >= 2:
                return self._latency_result(host, "http", stats)
            errors.append(f"{host}: 无有效响应")

        if not cancel.is_set():
            icmp = self.ping_test("www.baidu.com", count=5, cancel=cancel)
            if icmp["success"]:
                return icmp
        return {
            "host": "", "method": "", "avg_latency": 0, "p50": 0, "p95": 0,
            "jitter_ms": 0, "loss_rate": 100, "min_latency": 0, "max_latency": 0,
            "samples": 0, "success": False,
            "error": "；".join(errors) or "测速已取消",
        }

    @staticmethod
    def _latency_result(host, method, stats):
        return {
            "host": host,
            "method": method,
            "avg_latency": stats.mean,
            "p50": stats.p50,
            "p95": stats.p95,
            "jitter_ms": stats.jitter,
            "loss_rate": stats.loss,
            "min_latency": stats.min,
            "max_latency": stats.max,
            "samples": stats.count,
            "success": True,
        }

    def ping_test(self, host="www.baidu.com", count=5, timeout_ms=2000, cancel=None):
        """ICMP 延迟采样，返回平均/最小/最大/抖动/丢包率（保留旧字段）。"""
        result = icmp_latency(host, count=count, timeout_ms=timeout_ms,
                              cancel=cancel or self._cancel)
        stats = result["stats"]
        if not result["success"]:
            return self._empty_ping_result(host)
        data = self._latency_result(host, "icmp", stats)
        data["samples"] = stats.count
        return data

    @staticmethod
    def _empty_ping_result(host):
        return {
            "host": host, "method": "icmp", "avg_latency": 0, "p50": 0, "p95": 0,
            "jitter_ms": 0, "min_latency": 0, "max_latency": 0,
            "loss_rate": 100, "samples": 0, "success": False,
        }

    def multi_ping_test(self, hosts, count=3):
        """并发测量多个目标的延迟，供诊断模块使用（不阻塞单个慢目标）"""
        results = {}

        def one(host):
            return self.ping_test(host, count=count)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(hosts)) as ex:
            futs = {ex.submit(one, h): h for h in hosts}
            for f in concurrent.futures.as_completed(futs):
                results[futs[f]] = f.result()
        return results

    # ---------------- 吞吐阶段公共 ----------------
    def _phase_budget(self, phase):
        """按总流量预算拆分下载/上传阶段（字节）。"""
        try:
            total = float(self.config.get("data_cap_mb", 300)) * 1024 * 1024
        except (TypeError, ValueError):
            total = 300 * 1024 * 1024
        total = max(20 * 1024 * 1024, total)
        return int(total * (0.65 if phase == "download" else 0.35))

    def _smart_deadline(self, start, hard_deadline, budget, meter, locked):
        """按已测得速率把阶段时长压到「预算/速率」，限制在 4–12 秒。"""
        if locked:
            return hard_deadline
        if time.monotonic() - start < 1.0:
            return hard_deadline
        rate = meter.recent_mbps()
        if rate <= 0:
            return hard_deadline
        min_duration = float(self.config.get("min_duration", MIN_DURATION))
        target = budget * 8 / (rate * 1e6)
        target = _clamp(target, min_duration, max(0.5, hard_deadline - start))
        return start + target

    def _start_loaded_probe(self):
        """开始满载延迟采样；返回 (stop_event, thread, holder) 或 None。"""
        url = self._ping_url()
        if not url:
            return None
        stop_event = threading.Event()
        holder = {}

        def run():
            try:
                holder["result"] = loaded_latency_probe(url, stop_event)
            except Exception:  # noqa: BLE001 - 满载采样失败不影响主测速
                holder["result"] = None

        thread = threading.Thread(target=run, daemon=True,
                                  name="speed-loaded-latency")
        thread.start()
        return stop_event, thread, holder

    def _finish_loaded_probe(self, probe, idle_p50, direction):
        if probe is None:
            return None
        stop_event, thread, holder = probe
        stop_event.set()
        thread.join(1.5)
        result = holder.get("result")
        if not result or not result.get("success"):
            return None
        stats = result["stats"]
        idle = float(idle_p50 or self._idle_p50 or 0.0)
        # 用中位数比较，避免满载窗口里的个别尖峰把评级放大
        added = max(0.0, float(stats.p50) - idle) if idle else 0.0
        return {
            "direction": direction,
            "p50": stats.p50,
            "p95": stats.p95,
            "added_ms": round(added, 1),
            "samples": stats.count,
        }

    # ---------------- 下载测速（多流 + 稳定窗口） ----------------
    def download_speed_test(self, progress_callback=None, live_callback=None,
                            duration=None, cancel=None, idle_p50=None):
        """多流并发下载，按稳定窗口计算吞吐，实时上报瞬时速度。"""
        cancel = cancel or self._cancel
        self._phase_stop.clear()
        if cancel.is_set():
            return {"success": False, "cancelled": True}
        idle_p50 = self._idle_p50 if idle_p50 is None else idle_p50
        max_duration = _clamp(
            float(duration or DL_DURATION), 0.5,
            float(self.config.get("max_duration", MAX_DURATION)))
        self._dl_urls = self._download_urls()
        budget = self._phase_budget("download")
        self._traffic_budget = _TrafficBudget(budget)
        meter = ThroughputMeter()
        start = time.monotonic()
        hard_deadline = start + max_duration
        deadline = hard_deadline
        locked = False
        started_streams = 0
        growth = list(DL_GROWTH_STEPS)
        loaded = self._start_loaded_probe()

        with concurrent.futures.ThreadPoolExecutor(
                max_workers=DL_MAX_STREAMS) as executor:
            futures = {}

            def spawn(count):
                nonlocal started_streams
                for sid in range(started_streams, min(count, DL_MAX_STREAMS)):
                    futures[executor.submit(
                        self._download_stream, sid, deadline, meter, cancel)] = sid
                started_streams = min(count, DL_MAX_STREAMS)

            spawn(DL_STREAMS)
            while time.monotonic() < deadline and not cancel.is_set():
                time.sleep(LIVE_INTERVAL)
                live = meter.recent_mbps()
                if live_callback and live > 0:
                    live_callback(live)
                elapsed = time.monotonic() - start
                if progress_callback:
                    progress = max(elapsed / max_duration,
                                   meter.total_bytes / max(1, budget))
                    progress_callback(min(99, int(progress * 100)))
                if growth and elapsed >= growth[0]:
                    growth.pop(0)
                    spawn(started_streams + 2)
                if not locked:
                    new_deadline = self._smart_deadline(
                        start, hard_deadline, budget, meter, locked)
                    if new_deadline < hard_deadline:
                        deadline = max(new_deadline, time.monotonic() + 0.3)
                        locked = True
                if meter.total_bytes >= budget or all(f.done() for f in futures):
                    break
            self._phase_stop.set()
            self._close_open_streams()
            concurrent.futures.wait(futures, timeout=1.5)

        elapsed = max(time.monotonic() - start, 0.1)
        loaded_result = self._finish_loaded_probe(loaded, idle_p50, "download")
        if cancel.is_set() and meter.total_bytes <= 10240:
            return {"success": False, "cancelled": True}
        if meter.total_bytes <= 10240:
            return {"success": False, "error": DOWNLOAD_FAIL_HINT}

        window = min(DL_WINDOW, max(elapsed - 0.5, 1.0))
        result = meter.result(window=window, ramp=DL_RAMP)
        mbps = result["mbps"]
        if mbps <= 0:
            mbps = meter.total_bytes / elapsed * 8 / 1e6
        stability = stability_cv(
            result.get("rates")
            or throughput_bins(meter.events(), bin_seconds=LIVE_INTERVAL,
                               ramp=DL_RAMP))
        if progress_callback:
            progress_callback(100)
        return {
            "speed_bps": mbps * 1e6 / 8,
            "speed_kbps": round(mbps * 1000, 1),
            "speed_mbps": round(mbps, 1),
            "peak_mbps": round(max(result["peak_mbps"], meter.peak_mbps), 1),
            "sources": result["streams"] or 1,
            "streams": result["streams"],
            "downloaded_kb": round(meter.total_bytes / 1024, 1),
            "traffic_bytes": meter.total_bytes,
            "duration_s": round(elapsed, 1),
            "window_s": result["window"],
            "method": "stable-window",
            "unit": "Mbps",
            "server": self.server.name if self.server else "",
            "stability": stability,
            "loaded": loaded_result,
            "success": True,
        }

    def _download_stream(self, stream_id, deadline, meter, cancel):
        """一条下载连接：轮换测速源，直到截止时间、预算用尽或全部源失败。"""
        urls = self._dl_urls or self._download_urls()
        index = stream_id
        failures = 0
        while (not cancel.is_set() and not self._phase_stop.is_set()
               and time.monotonic() < deadline):
            url = urls[index % len(urls)]
            index += 1
            got = self._fetch_stream(url, deadline, meter, stream_id, cancel)
            if got <= 0:
                failures += 1
                if failures >= len(urls):
                    break
                time.sleep(0.2)
            else:
                failures = 0
        return

    def _fetch_stream(self, url, deadline, meter, stream_id, cancel):
        """流式读取单个 URL，按块记入 meter。返回本次读取字节数。"""
        got = 0
        timeout = max(1.5, min(4.0, deadline - time.monotonic() + 0.5))
        try:
            request = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 NetHelper/2.3",
                "Accept-Encoding": "identity",
            })
            with self._http_opener()(request, timeout=timeout) as response:
                with self._conn_lock:
                    self._dl_responses.add(response)
                try:
                    while (not cancel.is_set()
                           and not self._phase_stop.is_set()
                           and time.monotonic() < deadline):
                        budget = getattr(self, "_traffic_budget", None)
                        requested = budget.take(CHUNK_BYTES) if budget else CHUNK_BYTES
                        if not requested:
                            break
                        chunk = response.read(requested)
                        if budget:
                            budget.refund(requested - len(chunk))
                        if not chunk:
                            break
                        got += len(chunk)
                        meter.add(time.monotonic(), len(chunk), stream_id)
                        if got >= DL_SOURCE_CAP:
                            break
                finally:
                    with self._conn_lock:
                        self._dl_responses.discard(response)
        except (urllib.error.URLError, OSError, socket.timeout,
                http.client.HTTPException, ValueError):
            pass
        return got

    # ---------------- 上传测速（多流 keep-alive POST） ----------------
    def upload_speed_test(self, progress_callback=None, live_callback=None,
                          duration=None, cancel=None, idle_p50=None):
        """多流并行 POST，分片随实测速率自适应，按稳定窗口计算上行带宽。"""
        cancel = cancel or self._cancel
        self._phase_stop.clear()
        if cancel.is_set():
            return {"success": False, "cancelled": True}
        endpoint = self._upload_url()
        if not endpoint:
            return {"success": False, "error": UPLOAD_FAIL_HINT}
        idle_p50 = self._idle_p50 if idle_p50 is None else idle_p50
        max_duration = _clamp(
            float(duration or UL_DURATION), 0.5,
            float(self.config.get("max_duration", MAX_DURATION)))
        budget = self._phase_budget("upload")
        self._traffic_budget = _TrafficBudget(budget)
        meter = ThroughputMeter()
        start = time.monotonic()
        hard_deadline = start + max_duration
        deadline = hard_deadline
        locked = False
        loaded = self._start_loaded_probe()

        with concurrent.futures.ThreadPoolExecutor(
                max_workers=UL_STREAMS) as executor:
            futures = [executor.submit(
                self._upload_stream, sid, deadline, meter, cancel)
                for sid in range(UL_STREAMS)]
            while time.monotonic() < deadline and not cancel.is_set():
                time.sleep(LIVE_INTERVAL)
                live = meter.recent_mbps()
                if live_callback and live > 0:
                    live_callback(live)
                elapsed = time.monotonic() - start
                if progress_callback:
                    progress = max(elapsed / max_duration,
                                   meter.total_bytes / max(1, budget))
                    progress_callback(min(99, int(progress * 100)))
                if not locked:
                    new_deadline = self._smart_deadline(
                        start, hard_deadline, budget, meter, locked)
                    if new_deadline < hard_deadline:
                        deadline = max(new_deadline, time.monotonic() + 0.3)
                        locked = True
                if meter.total_bytes >= budget or all(f.done() for f in futures):
                    break
            self._phase_stop.set()
            self._close_open_streams()
            concurrent.futures.wait(futures, timeout=1.5)

        elapsed = max(time.monotonic() - start, 0.1)
        loaded_result = self._finish_loaded_probe(loaded, idle_p50, "upload")
        if cancel.is_set() and meter.total_bytes <= 10240:
            return {"success": False, "cancelled": True}
        if meter.total_bytes <= 10240:
            return {"success": False, "error": UPLOAD_FAIL_HINT}

        window = min(DL_WINDOW, max(elapsed - 0.5, 1.0))
        result = meter.result(window=window, ramp=DL_RAMP)
        mbps = result["mbps"]
        if mbps <= 0:
            mbps = meter.total_bytes / elapsed * 8 / 1e6
        stability = stability_cv(
            result.get("rates")
            or throughput_bins(meter.events(), bin_seconds=LIVE_INTERVAL,
                               ramp=DL_RAMP))
        if progress_callback:
            progress_callback(100)
        return {
            "speed_bps": mbps * 1e6 / 8,
            "speed_kbps": round(mbps * 1000, 1),
            "speed_mbps": round(mbps, 1),
            "peak_mbps": round(meter.peak_mbps, 1),
            "connections": result["streams"] or 1,
            "uploaded_kb": round(meter.total_bytes / 1024, 1),
            "traffic_bytes": meter.total_bytes,
            "duration_s": round(elapsed, 1),
            "window_s": result["window"],
            "method": "stable-window",
            "unit": "Mbps",
            "server": self.server.name if self.server else "",
            "stability": stability,
            "loaded": loaded_result,
            "success": True,
        }

    def _upload_stream(self, stream_id, deadline, meter, cancel):
        """一条上传连接：分片自适应，请求体写完即计数，响应只用于探活。"""
        endpoint = self._upload_url()
        if not endpoint:
            return 0
        parsed = urllib.parse.urlsplit(endpoint)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        headers = {
            "Content-Type": "application/octet-stream",
            "User-Agent": "Mozilla/5.0 NetHelper/2.3",
        }
        buffer = bytes(UL_MAX_POST)
        chunk_size = UL_MIN_POST
        sent_total = 0
        conn = None
        try:
            while (not cancel.is_set() and not self._phase_stop.is_set()
                   and time.monotonic() < deadline and sent_total < UL_TOTAL_CAP):
                if conn is None:
                    try:
                        conn = http_connection(parsed, timeout=4)
                        conn.connect()
                    except (OSError, http.client.HTTPException, socket.timeout):
                        time.sleep(0.1)
                        break
                    self._register_conn(conn)
                budget = getattr(self, "_traffic_budget", None)
                allowed = budget.take(chunk_size) if budget else chunk_size
                if not allowed:
                    break
                payload = buffer[:allowed]
                started = time.monotonic()
                try:
                    conn.request("POST", path, body=payload, headers=headers)
                except (OSError, http.client.HTTPException, socket.timeout):
                    self._close_conn(conn)
                    conn = None
                    time.sleep(0.05)
                    continue
                sent_at = time.monotonic()
                meter.add(sent_at, len(payload), stream_id)
                sent_total += len(payload)

                status = 0
                will_close = False
                try:
                    response = conn.getresponse()
                    response.read()
                    status = response.status
                    will_close = response.will_close
                except (OSError, http.client.HTTPException, socket.timeout):
                    self._close_conn(conn)
                    conn = None
                    continue
                if status in (411, 413, 501):
                    # 服务端限制 POST 大小：降档后重试，降到下限仍失败则放弃该流
                    chunk_size = max(64 * 1024, chunk_size // 2)
                    if chunk_size <= 64 * 1024:
                        break
                    continue
                if status >= 400:
                    break
                if will_close:
                    self._close_conn(conn)
                    conn = None
                rate = len(payload) / max(sent_at - started, 1e-3)
                chunk_size = int(_clamp(rate * 1.5, UL_MIN_POST, UL_MAX_POST))
        finally:
            if conn is not None:
                self._close_conn(conn)
        return sent_total

    # ---------------- 完整测速 ----------------
    def run_full_test(self, progress_callback=None, status_callback=None,
                      live_callback=None, uplive_callback=None,
                      duration=None, upload_duration=None):
        """完整测速：延迟 → 下载 → 上传（支持实时回调与中途取消）。"""
        self._phase_stop.clear()
        self.is_running = True
        results = {}
        try:
            if status_callback:
                status_callback("1/3 正在测试网络延迟...")
            results["ping"] = self.latency_test()
            self._idle_p50 = (results["ping"].get("p50")
                              if results["ping"].get("success") else None)
            results["latency_stats"] = dict(results["ping"])
            if self.config.get("fetch_ip"):
                try:
                    from .speed_servers import fetch_ip_info
                    self._ip_info = fetch_ip_info(self.server)
                except Exception:  # noqa: BLE001 - 出口信息失败不影响测速
                    self._ip_info = {}
            results["server"] = {
                "id": getattr(self.server, "id", ""),
                "name": getattr(self.server, "name", ""),
                "host": getattr(self.server, "host", ""),
                "kind": getattr(self.server, "kind", ""),
                "sponsor": getattr(self.server, "sponsor", ""),
                "latency_ms": results["ping"].get("p50") or 0,
                **self._ip_info,
            }
            if progress_callback:
                progress_callback(8)

            if self._cancel.is_set():
                results["cancelled"] = True
                return results

            if status_callback:
                status_callback("2/3 正在测速：多流并发下载...")

            def down_progress(p):
                if progress_callback:
                    progress_callback(8 + int(p * 0.55))

            results["download"] = self.download_speed_test(
                down_progress, live_callback, duration=duration)

            if progress_callback:
                progress_callback(64)

            if self._cancel.is_set():
                results["cancelled"] = True
                return results

            if status_callback:
                status_callback("3/3 正在测速：多流并发上传...")

            def up_progress(p):
                if progress_callback:
                    progress_callback(64 + int(p * 0.31))

            results["upload"] = self.upload_speed_test(
                up_progress, uplive_callback, duration=upload_duration)

            self._aggregate_quality(results)
            if progress_callback:
                progress_callback(100)
            if status_callback:
                status_callback("测速完成！")
            return results
        finally:
            self.is_running = False

    def _aggregate_quality(self, results):
        """把下载/上传的满载延迟与稳定性汇总成缓冲膨胀评级。"""
        down = (results.get("download") or {}).get("loaded") or {}
        up = (results.get("upload") or {}).get("loaded") or {}
        idle = self._idle_p50 or 0
        added_down = float(down.get("added_ms") or 0)
        added_up = float(up.get("added_ms") or 0)
        added = max(added_down, added_up)
        direction = "download" if added_down >= added_up else "upload"
        results["loaded_latency"] = {
            "idle_p50": idle,
            "down_p50": down.get("p50"),
            "down_p95": down.get("p95"),
            "up_p50": up.get("p50"),
            "up_p95": up.get("p95"),
            "added_down": round(added_down, 1),
            "added_up": round(added_up, 1),
        }
        if down or up:
            results["bufferbloat"] = {
                "grade": bufferbloat_grade(added),
                "added_ms": round(added, 1),
                "direction": direction,
            }
        else:
            results["bufferbloat"] = {
                "grade": "unknown", "added_ms": 0, "direction": ""}
        download = results.get("download") or {}
        upload = results.get("upload") or {}
        stability = download.get("stability") if download.get("success") else None
        if not stability or stability.get("grade") == "unknown":
            stability = upload.get("stability")
        results["stability"] = stability or {
            "cv": 0.0, "grade": "unknown", "samples": 0}
        results["traffic_bytes"] = (
            int(download.get("traffic_bytes") or 0)
            + int(upload.get("traffic_bytes") or 0))
        results["unit"] = "Mbps"

    # ---------------- 评级 ----------------
    def get_speed_level(self, speed_mbps):
        """根据网速给出评级（新手友好的描述）"""
        if speed_mbps >= 100:
            return "非常快", "ok", "您的网速非常快，可以流畅观看4K视频和玩大型游戏"
        elif speed_mbps >= 50:
            return "很快", "ok", "您的网速很快，可以流畅观看高清视频和玩网络游戏"
        elif speed_mbps >= 20:
            return "良好", "ok", "您的网速良好，可以流畅观看视频和浏览网页"
        elif speed_mbps >= 10:
            return "一般", "warning", "您的网速一般，浏览网页没问题，看高清视频可能会卡顿"
        elif speed_mbps >= 4:
            return "较慢", "warning", "您的网速较慢，建议关闭其他占用网速的程序"
        else:
            return "很慢", "error", "您的网速很慢，可能会影响正常使用，请检查网络"

    def get_latency_level(self, latency_ms):
        """根据延迟给出评级"""
        if latency_ms <= 30:
            return "极速", "ok", "网络延迟极低，玩游戏体验极佳"
        elif latency_ms <= 60:
            return "良好", "ok", "网络延迟良好，日常使用和游戏都没问题"
        elif latency_ms <= 100:
            return "一般", "warning", "网络延迟一般，浏览网页没问题，玩游戏可能有轻微卡顿"
        elif latency_ms <= 200:
            return "较高", "warning", "网络延迟较高，可能会影响游戏体验"
        else:
            return "很高", "error", "网络延迟很高，会严重影响上网体验"
