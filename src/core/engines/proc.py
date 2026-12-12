"""外部进程管理：隐藏控制台、可取消、随主程序退出。

所有引擎子进程都必须经过这里，避免出现：
  - 黑色 cmd 窗口闪一下；
  - 主程序退出后 aria2c 残留；
  - 父进程被 kill 但 grandchildren 继续跑。
"""

import ctypes
import os
import subprocess
import sys
import time
from dataclasses import dataclass

from core.cmd_utils import STATUS_CANCELLED, STATUS_OK, STATUS_TIMEOUT, smart_decode

CREATE_NO_WINDOW = 0x08000000
_JOB_HANDLES = []


@dataclass
class ProcResult:
    returncode: int
    stdout: str
    stderr: str
    status: str
    duration_ms: float


def _win_kwargs():
    return {"creationflags": CREATE_NO_WINDOW} if sys.platform == "win32" else {}


if sys.platform == "win32":
    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", ctypes.c_ulong),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_ulong),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_ulong),
            ("SchedulingClass", ctypes.c_ulong),
        ]

    class _EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BASIC_LIMIT),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


def _assign_job(proc):
    """把子进程放进 kill-on-close 的 Job Object；失败不影响主流程。"""
    if sys.platform != "win32":
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [
            ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        kernel32.AssignProcessToJobObject.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p]
        kernel32.AssignProcessToJobObject.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return
        info = _EXTENDED_LIMIT()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject(
            ctypes.c_void_p(job), 9, ctypes.byref(info), ctypes.sizeof(info))
        handle = kernel32.OpenProcess(0x0100 | 0x0001, False, proc.pid)
        if handle:
            kernel32.AssignProcessToJobObject(
                ctypes.c_void_p(job), ctypes.c_void_p(handle))
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        _JOB_HANDLES.append(job)
    except Exception:
        pass


def _kill(proc, wait=1.0):
    """先 terminate，再 kill；Job Object 会一起清理子进程树。"""
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                proc.kill()
    except OSError:
        pass


def run_capture(argv, timeout=10.0, cancel=None, cwd=None, env=None):
    """运行一次短命令并捕获输出；支持取消与超时。"""
    argv = [str(part) for part in argv]
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, cwd=cwd, env=env, **_win_kwargs())
    except FileNotFoundError:
        return ProcResult(-1, "", "", "not_found", 0.0)
    except OSError as exc:
        return ProcResult(-1, "", str(exc), "error", 0.0)

    _assign_job(proc)
    deadline = started + max(0.1, float(timeout))
    status = STATUS_OK
    out = err = b""
    while True:
        try:
            out, err = proc.communicate(timeout=0.05)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                status = STATUS_CANCELLED
                _kill(proc)
                break
            if time.monotonic() >= deadline:
                status = STATUS_TIMEOUT
                _kill(proc)
                break
    try:
        proc.wait(timeout=1)
    except (subprocess.TimeoutExpired, OSError):
        pass
    if proc.returncode not in (0, None) and status == STATUS_OK:
        status = "error"
    return ProcResult(
        proc.returncode if proc.returncode is not None else -1,
        smart_decode(out), smart_decode(err), status,
        (time.monotonic() - started) * 1000.0,
    )


class ChildProcess:
    """长驻子进程（如 aria2c daemon）。stdout/stderr 丢弃，状态靠 RPC。"""

    def __init__(self, argv, cwd=None, env=None):
        self.argv = [str(part) for part in argv]
        self.cwd = cwd
        self.env = env
        self.proc = None

    def start(self):
        self.proc = subprocess.Popen(
            self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, cwd=self.cwd, env=self.env,
            **_win_kwargs())
        _assign_job(self.proc)
        return self.proc

    def poll(self):
        return self.proc.poll() if self.proc else None

    def stop(self, wait=1.5):
        if self.proc is not None:
            _kill(self.proc, wait)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_exc):
        self.stop()
