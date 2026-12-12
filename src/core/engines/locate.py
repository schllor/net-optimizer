"""引擎发现：系统已装 -> 本程序下载 -> 随包内置。

只做路径与版本探测，不启动长驻进程；所有失败都返回 (None, "")，
由注册表继续尝试下一个候选。
"""

import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

from core.paths import get_app_dir, get_data_dir

_VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+)?)")


def managed_root():
    return Path(get_data_dir()) / "engines"


def bundled_root():
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS) / "engines"
    return Path(get_app_dir()) / "engines"


def _version_key(name):
    return tuple(int(part) for part in re.findall(r"\d+", name)[:3])


def _under(root, engine_id, exe_name):
    base = Path(root) / engine_id
    if not base.is_dir():
        return None
    direct = base / exe_name
    if direct.is_file():
        return direct
    versions = [p for p in base.iterdir() if p.is_dir()]
    for folder in sorted(versions, key=lambda p: _version_key(p.name),
                         reverse=True):
        candidate = folder / exe_name
        if candidate.is_file():
            return candidate
    return None


def find(engine_id, exe_name):
    """返回 (路径, 来源)。来源是 managed/bundled/system。"""
    path = _under(managed_root(), engine_id, exe_name)
    if path:
        return str(path), "managed"
    path = _under(bundled_root(), engine_id, exe_name)
    if path:
        return str(path), "bundled"
    found = shutil.which(exe_name)
    if found:
        return found, "system"
    return None, ""


def version_of(exe, args=("--version",), timeout=3.0):
    """读取版本号；失败返回空串。"""
    from .proc import run_capture

    try:
        result = run_capture([exe, *args], timeout=timeout)
    except Exception:
        return ""
    text = (result.stdout or "") + (result.stderr or "")
    match = _VERSION_RE.search(text)
    return match.group(1) if match else ""


def sha256_file(path, chunk=256 * 1024):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def is_valid_sha256(value):
    return bool(re.fullmatch(r"[0-9a-fA-F]{64}", str(value or "").strip()))
