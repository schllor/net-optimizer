"""aria2 引擎适配器：通过 JSON-RPC 复用成熟下载内核。

设计要点：
  - 门面对象复刻 `core.downloader.Downloader` 的轮询属性，页面/测试无需改动。
  - aria2 不可用时自动切换为内置下载器（同一个对象委托），保证不中断。
  - 守护进程用 `--stop-with-process` + Job Object 双保险，退出不留孤儿。
  - RPC 只监听 127.0.0.1，并使用每次启动随机的 secret。
"""

import json
import os
import secrets
import socket
import threading
import time
import urllib.parse
import urllib.request
from urllib.error import URLError

from core.downloader import (
    DownloadError, guess_filename, is_private_host, sanitize_filename,
    validate_url,
)
from core.mirror import build_mirror_urls, is_mirrorable

from .locate import find, version_of
from .proc import ChildProcess
from .registry import Provider, register
from .types import DOWNLOAD, EngineError, EngineInfo, EngineUnavailable

ARIA2_ERRORS = {
    "1": "下载失败：未知错误",
    "2": "下载超时",
    "3": "资源不存在（404）",
    "4": "资源不存在（404）",
    "5": "下载速度过慢，已中止",
    "6": "网络连接失败",
    "8": "服务器不支持断点续传",
    "9": "磁盘空间不足",
    "11": "同一任务已在下载",
    "13": "同名文件已存在",
    "16": "无法创建文件",
    "17": "文件系统错误",
    "18": "无法创建目录",
    "19": "域名解析失败",
    "22": "服务器返回错误响应",
    "23": "重定向次数过多",
    "24": "需要身份验证",
}


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Aria2Downloader:
    """与 Downloader 同形的门面；失败时委托给内置实现。"""

    def __init__(self, url, save_dir, max_workers=None, mirror=False):
        self.url = str(url or "").strip()
        self.orig_url = self.url
        self.save_dir = save_dir
        self.max_workers = max(1, min(16, int(max_workers or 8)))
        self.max_conn = self.max_workers
        self.mirror = bool(mirror)
        self.mirror_used = False
        self.mirror_source = ""
        self.filename = ""
        self.filepath = ""
        self.final_path = ""
        self.state_path = ""
        self.total_size = 0
        self.supports_range = True
        self.done_bytes = 0
        self.resumed = False
        self.completed = False
        self.error = None
        self.retries = 0
        self.probed = False
        self.active_workers = 0
        self.conn_limit = self.max_workers
        self.backoff_count = 0
        self._single_mode = False
        self._cond_lock = threading.RLock()

        self._cancel = threading.Event()
        self._paused = threading.Event()
        self._status = None
        self._bitfield = ""
        self._delegate = None
        self._proc = None
        self._exe = ""
        self._port = 0
        self._secret = ""
        self._gid = ""
        self._rpc_opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}))

    # ------------------------------------------------------------ 公开属性
    @property
    def percent(self):
        if self._delegate is not None:
            return self._delegate.percent
        if not self.total_size:
            return 0.0
        return max(0.0, min(100.0, self.done_bytes * 100.0 / self.total_size))

    @property
    def active_sources(self):
        return []

    def _validator(self):
        if self._delegate is not None:
            return self._delegate._validator()
        return None, None

    def lane_snapshot(self, limit=16):
        if self._delegate is not None:
            return self._delegate.lane_snapshot(limit)
        if not self._bitfield or not self.total_size:
            return [], self.total_size
        try:
            bits = bin(int(self._bitfield, 16))[2:].zfill(len(self._bitfield) * 4)
        except ValueError:
            return [], self.total_size
        pieces = len(bits)
        if not pieces:
            return [], self.total_size
        span = self.total_size / pieces
        ranges = []
        start = 0
        current = bits[0]
        for index in range(1, pieces + 1):
            if index == pieces or bits[index] != current:
                begin = int(start * span)
                end = int(index * span)
                pos = end if current == "1" else begin
                if len(ranges) < limit:
                    ranges.append((begin, pos, end))
                start = index
                if index < pieces:
                    current = bits[index]
        return ranges, self.total_size

    def is_paused(self):
        return self._delegate.is_paused() if self._delegate else self._paused.is_set()

    def is_cancelled(self):
        return self._cancel.is_set()

    # ------------------------------------------------------------ 生命周期
    def probe(self, cancel=None):
        error = validate_url(self.url)
        if error:
            raise DownloadError(error)
        try:
            self._ensure_daemon()
            self._add_uri()
            self._wait_metadata(cancel)
            self.probed = True
            return False
        except EngineUnavailable as exc:
            if self._cancel.is_set():
                raise
            self._use_builtin(reason=str(exc))
            result = self._delegate.probe(cancel=cancel)
            self._sync_from_delegate()
            return result

    def start(self, timeout=None):
        if self._delegate is not None:
            result = self._delegate.start(timeout=timeout)
            self._sync_from_delegate()
            return result
        if not self.probed:
            self.probe()
            if self._delegate is not None:
                return self.start(timeout=timeout)

        started = time.monotonic()
        idle_since = started
        last_bytes = -1
        while True:
            if self._cancel.is_set():
                self._remove()
                self.shutdown()
                return self
            try:
                info = self._tell()
            except EngineError:
                if self._cancel.is_set():
                    return self       # 用户取消：不要覆盖成"引擎异常退出"
                # daemon 意外退出：保留 .part，交给下次续传。
                self.error = "下载引擎异常退出，进度已保存"
                self.shutdown()
                return self
            if info is None:
                time.sleep(0.25)
                continue

            self._apply_status(info)
            if info.get("status") == "complete":
                self._publish()
                self.shutdown()
                return self
            if info.get("status") == "error":
                code = str(info.get("errorCode", ""))
                self.error = ARIA2_ERRORS.get(
                    code, info.get("errorMessage") or "下载失败")
                self.shutdown()
                return self

            if int(info.get("completedLength", 0)) > last_bytes:
                last_bytes = int(info.get("completedLength", 0))
                idle_since = time.monotonic()
            if timeout and time.monotonic() - started > timeout:
                self.error = "下载超时，进度已保存"
                self._remove()
                self.shutdown()
                return self
            if time.monotonic() - idle_since > 45 and not self._paused.is_set():
                self.error = "下载停滞，进度已保存"
                self._remove()
                self.shutdown()
                return self
            time.sleep(0.5)

    def pause(self):
        if self._delegate is not None:
            self._delegate.pause()
            return
        self._paused.set()
        self._background(lambda: self._safe_rpc("aria2.pause", [self._gid]))

    def resume(self):
        if self._delegate is not None:
            self._delegate.resume()
            return
        self._paused.clear()
        self._background(lambda: self._safe_rpc("aria2.unpause", [self._gid]))

    def cancel(self):
        self._cancel.set()
        if self._delegate is not None:
            self._delegate.cancel()
            return
        # RPC 可能阻塞：取消必须在后台完成，不能卡住 GUI 线程。
        self._background(self._cancel_remote)

    def _background(self, fn):
        threading.Thread(target=fn, daemon=True, name="netdl-aria2").start()

    def _safe_rpc(self, method, params):
        try:
            self._rpc(method, params)
        except EngineError:
            pass

    def _cancel_remote(self):
        self._remove()
        self.shutdown()

    def shutdown(self):
        if self._proc is not None:
            self._proc.stop()
            self._proc = None

    # ------------------------------------------------------------ aria2 RPC
    def _ensure_daemon(self):
        if self._proc is not None and self._proc.poll() is None:
            return
        exe, _origin = find("aria2", "aria2c.exe")
        if not exe:
            raise EngineUnavailable("未找到 aria2c")
        self._exe = exe
        self._port = _free_port()
        self._secret = secrets.token_hex(16)
        self._proc = ChildProcess([
            exe,
            "--enable-rpc",
            f"--rpc-listen-port={self._port}",
            "--rpc-listen-all=false",
            f"--rpc-secret={self._secret}",
            f"--stop-with-process={os.getpid()}",
            "--no-conf",
            "--quiet=true",
            "--console-log-level=warn",
            "--summary-interval=0",
            "--download-result=hide",
            "--file-allocation=none",
            "--auto-file-renaming=false",
            "--allow-overwrite=true",
            "--max-concurrent-downloads=1",
        ])
        try:
            self._proc.start()
        except OSError as exc:
            self._proc = None
            raise EngineUnavailable(f"aria2c 启动失败：{exc}") from exc

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                self._rpc("aria2.getVersion")
                return
            except EngineError:
                if self._proc.poll() is not None:
                    raise EngineUnavailable("aria2c 启动后立即退出")
                time.sleep(0.15)
        raise EngineUnavailable("aria2c 启动超时")

    def _rpc(self, method, params=None):
        payload = {
            "jsonrpc": "2.0",
            "id": "nethelper",
            "method": method,
            "params": [f"token:{self._secret}", *(params or [])],
        }
        request = urllib.request.Request(
            f"http://127.0.0.1:{self._port}/jsonrpc",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self._rpc_opener.open(request, timeout=5) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (URLError, OSError, ValueError) as exc:
            raise EngineError(f"aria2 RPC 不可用：{exc}") from exc
        if data.get("error"):
            raise EngineError(str(data["error"].get("message", "RPC 错误")))
        return data.get("result")

    def _add_uri(self):
        filename = sanitize_filename(guess_filename(self.url)) or "download.bin"
        self.filename = filename
        self.filepath = os.path.join(self.save_dir, filename + ".part")
        self.final_path = os.path.join(self.save_dir, filename)
        self.state_path = self.final_path + ".netmeta.json"

        uris = [self.url]
        if self.mirror and is_mirrorable(self.url):
            candidates = build_mirror_urls(self.url)
            uris = [uri for uri in candidates if not is_private_host(
                urllib.parse.urlsplit(uri).hostname or "")]
            if len(uris) > 1:
                self.mirror_used = True
        options = {
            "dir": self.save_dir,
            "out": filename + ".part",
            "split": str(self.max_workers),
            "max-connection-per-server": str(self.max_workers),
            "min-split-size": "1M",
            "continue": "true",
            "file-allocation": "none",
            "auto-file-renaming": "false",
            "allow-overwrite": "true",
            "content-disposition-default-utf8": "true",
        }
        self._gid = self._rpc("aria2.addUri", [uris, options])

    def _wait_metadata(self, cancel=None):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                self._remove()
                raise EngineUnavailable("已取消")
            info = self._tell()
            if info:
                self._apply_status(info)
                if self.total_size or info.get("status") in (
                        "active", "complete", "error"):
                    return
            time.sleep(0.15)
        raise EngineUnavailable("aria2 探测超时")

    def _tell(self):
        if not self._gid:
            return None
        return self._rpc("aria2.tellStatus", [self._gid, [
            "gid", "status", "totalLength", "completedLength",
            "downloadSpeed", "connections", "bitfield", "files",
            "errorCode", "errorMessage", "dir",
        ]])

    def _apply_status(self, info):
        self._status = info.get("status")
        if info.get("totalLength"):
            self.total_size = int(info["totalLength"])
        self.done_bytes = int(info.get("completedLength", 0) or 0)
        self.active_workers = int(info.get("connections", 0) or 0)
        self._bitfield = str(info.get("bitfield") or "")
        files = info.get("files") or []
        if files and files[0].get("path"):
            self.filepath = files[0]["path"]
            if self.filepath.endswith(".part"):
                self.final_path = self.filepath[:-5]
                self.filename = os.path.basename(self.final_path)

    def _remove(self):
        if not self._gid:
            return
        try:
            self._rpc("aria2.remove", [self._gid])
            self._rpc("aria2.removeDownloadResult", [self._gid])
        except EngineError:
            pass

    def _publish(self):
        source = self.filepath
        if not source or not os.path.exists(source):
            self.error = "保存下载文件失败：临时文件不存在"
            return
        target = self.final_path
        stem, ext = os.path.splitext(target)
        index = 2
        while os.path.exists(target):
            target = f"{stem}({index}){ext}"
            index += 1
        try:
            os.replace(source, target)
        except OSError as exc:
            self.error = f"保存下载文件失败：{exc}"
            return
        self.final_path = target
        self.filepath = target
        self.filename = os.path.basename(target)
        self.done_bytes = self.total_size or self.done_bytes
        self.completed = True

    # ------------------------------------------------------------ 回退
    def _use_builtin(self, reason=""):
        if self._delegate is not None:
            return
        from core.downloader import Downloader
        self.shutdown()
        self._delegate = Downloader(
            self.url, self.save_dir, max_workers=self.max_workers,
            mirror=self.mirror)
        try:
            self._delegate.engine_note = reason
        except Exception:
            pass
        self._sync_from_delegate()

    def _sync_from_delegate(self):
        delegate = self._delegate
        if delegate is None:
            return
        for name in (
            "filename", "filepath", "final_path", "state_path",
            "total_size", "supports_range", "done_bytes", "resumed",
            "completed", "error", "retries", "probed", "active_workers",
            "conn_limit", "backoff_count", "max_conn", "mirror_used",
            "mirror_source", "_single_mode",
        ):
            try:
                setattr(self, name, getattr(delegate, name))
            except AttributeError:
                pass


class Aria2Provider(Provider):
    info = EngineInfo(
        id="aria2", capability=DOWNLOAD, name="aria2c",
        origin="managed", license="GPL-2.0-or-later",
        source_url="https://github.com/aria2/aria2")

    def available(self):
        exe, origin = find("aria2", "aria2c.exe")
        if not exe:
            return False, "未安装"
        version = version_of(exe)
        self.info = EngineInfo(
            id="aria2", capability=DOWNLOAD, name="aria2c",
            version=version, origin=origin, path=exe,
            license="GPL-2.0-or-later",
            source_url="https://github.com/aria2/aria2")
        return True, ""

    def create(self, url, save_dir, max_workers=None, mirror=False, **_kw):
        return Aria2Downloader(
            url, save_dir, max_workers=max_workers, mirror=mirror)


register(Aria2Provider())
