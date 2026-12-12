"""按清单安装外部引擎：HTTPS 下载、SHA-256 校验、原子解压。

安全约束：
  - 清单里 SHA-256 未锁定时拒绝安装（不会执行来历不明的二进制）。
  - 只允许 HTTPS；压缩包内路径必须落在目标目录内。
  - 安装完成后写 `.installed.json`，供设置页展示版本与来源。
"""

import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from .locate import is_valid_sha256, managed_root, sha256_file
from .types import EngineError, EngineUnavailable


def _manifest_candidates():
    paths = []
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        paths.append(Path(sys._MEIPASS) / "engines.json")
    paths.append(Path(__file__).resolve().parents[3] / "packaging" / "engines.json")
    return paths


def manifest_path():
    for path in _manifest_candidates():
        if path.is_file():
            return path
    return None


def load_manifest():
    path = manifest_path()
    if path is None:
        raise EngineError("找不到 engines.json 清单")
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def get(engine_id, manifest=None):
    data = manifest if manifest is not None else load_manifest()
    for entry in data.get("engines", []):
        if entry.get("id") == engine_id:
            return entry
    return None


def _safe_extract(archive, dest):
    dest = Path(dest).resolve()
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            target = (dest / info.filename).resolve()
            if not str(target).startswith(str(dest)):
                raise EngineError("压缩包包含非法路径")
            zf.extract(info, dest)


def _find_exe(root, exe_name):
    direct = Path(root) / exe_name
    if direct.is_file():
        return direct
    for path in Path(root).rglob(exe_name):
        if path.is_file():
            return path
    return None


def install_from_archive(archive, entry, dest_root=None):
    """从本地压缩包安装（测试与离线场景复用）。"""
    engine_id = entry["id"]
    version = entry.get("version", "0")
    root = Path(dest_root) if dest_root else managed_root()
    target = root / engine_id / version
    if target.is_dir():
        return target

    with tempfile.TemporaryDirectory(
            prefix=f"engine-{engine_id}-", dir=str(root.parent)) as tmp:
        tmp_path = Path(tmp)
        _safe_extract(archive, tmp_path)
        exe = _find_exe(tmp_path, entry.get("exe", ""))
        if exe is None:
            raise EngineError(f"压缩包内找不到 {entry.get('exe')}")
        # staging 放在 exe 目录之外，避免把 staging 自己再移进 staging。
        staging = tmp_path.parent / f"{tmp_path.name}-stage"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        # 保留 exe 所在目录的全部文件（CLI 可能需要同目录 DLL/配置）。
        for item in exe.parent.iterdir():
            shutil.move(str(item), str(staging / item.name))
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        os.replace(staging, target)
        with open(target / ".installed.json", "w", encoding="utf-8") as handle:
            json.dump(entry, handle, ensure_ascii=False, indent=2)
    return target


def download(entry, dest, progress_cb=None, cancel=None, chunk=256 * 1024):
    """下载引擎压缩包。

    Python 的 OpenSSL 证书链在企业代理环境下可能缺少根证书，
    此时回退到 Windows 自带的 curl（schannel，走系统证书库）。
    两条路径最终都由 SHA-256 校验兜底。
    """
    url = str(entry.get("url", ""))
    if not url.startswith("https://"):
        raise EngineError("引擎下载地址必须是 HTTPS")

    try:
        return _download_urllib(url, dest, progress_cb, cancel, chunk)
    except urllib.error.URLError as exc:
        text = str(exc).lower()
        if "certificate" not in text and "ssl" not in text:
            raise
        return _download_curl(url, dest, progress_cb, cancel)


def _download_urllib(url, dest, progress_cb, cancel, chunk):
    request = urllib.request.Request(
        url, headers={"User-Agent": "NetHelper/1.0 engine-installer"})
    with urllib.request.urlopen(request, timeout=30) as response, \
            open(dest, "wb") as handle:
        total = int(response.headers.get("Content-Length") or 0)
        received = 0
        while True:
            if cancel is not None and cancel.is_set():
                raise EngineUnavailable("已取消引擎安装")
            block = response.read(chunk)
            if not block:
                break
            handle.write(block)
            received += len(block)
            if progress_cb and total:
                progress_cb(min(99, int(received * 100 / total)))
    if progress_cb:
        progress_cb(100)
    return dest


def _download_curl(url, dest, progress_cb, cancel):
    from .proc import run_capture

    exe = shutil.which("curl") or r"C:\Windows\System32\curl.exe"
    if not os.path.isfile(exe):
        raise EngineError("SSL 证书校验失败，且系统没有可用的 curl")
    if progress_cb:
        progress_cb(30)
    result = run_capture(
        [exe, "-L", "--fail", "--silent", "--show-error",
         "--connect-timeout", "30", "--max-time", "180",
         "-o", str(dest), url],
        timeout=200, cancel=cancel)
    if result.status == "cancelled":
        raise EngineUnavailable("已取消引擎安装")
    if result.status != "ok":
        raise EngineError(
            f"下载失败：{(result.stderr or result.stdout or '').strip()[:200]}")
    if progress_cb:
        progress_cb(100)
    return dest


def install(engine_id, progress_cb=None, cancel=None, manifest=None):
    entry = get(engine_id, manifest)
    if entry is None:
        raise EngineError(f"清单中没有引擎 {engine_id}")
    expected = str(entry.get("sha256", "")).strip()
    if not is_valid_sha256(expected):
        raise EngineUnavailable(
            f"{engine_id} 的清单尚未锁定 SHA-256，已拒绝安装")

    version = entry.get("version", "0")
    target = managed_root() / engine_id / version
    if target.is_dir():
        return target

    root = managed_root()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
            prefix=f"engine-{engine_id}-", dir=str(root)) as tmp:
        archive = Path(tmp) / "engine.zip"
        download(entry, archive, progress_cb, cancel)
        actual = sha256_file(archive)
        if actual.lower() != expected.lower():
            raise EngineError(
                f"{engine_id} 校验失败：期望 {expected[:12]}…，实际 {actual[:12]}…")
        return install_from_archive(archive, entry, dest_root=root)


def remove(engine_id):
    base = managed_root() / engine_id
    if base.is_dir():
        shutil.rmtree(base, ignore_errors=True)
        return True
    return False


def installed_version(engine_id):
    base = managed_root() / engine_id
    if not base.is_dir():
        return ""
    versions = sorted((p.name for p in base.iterdir() if p.is_dir()),
                      reverse=True)
    return versions[0] if versions else ""
