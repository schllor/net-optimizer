"""外部进程封装：输出、超时、取消与长驻进程清理。"""

import sys
import threading
import time

from core.engines.proc import ChildProcess, run_capture


def test_run_capture_reads_stdout():
    result = run_capture([sys.executable, "-c", "print('hello-engine')"])
    assert result.status == "ok"
    assert "hello-engine" in result.stdout


def test_run_capture_reports_not_found():
    result = run_capture(["definitely-not-a-program-xyz"])
    assert result.status == "not_found"


def test_run_capture_timeout():
    result = run_capture(
        [sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.3)
    assert result.status == "timeout"


def test_run_capture_cancel():
    cancel = threading.Event()
    timer = threading.Timer(0.2, cancel.set)
    timer.start()
    try:
        result = run_capture(
            [sys.executable, "-c", "import time; time.sleep(3)"],
            timeout=10, cancel=cancel)
    finally:
        timer.cancel()
    assert result.status == "cancelled"


def test_child_process_stop_is_idempotent():
    child = ChildProcess(
        [sys.executable, "-c", "import time; time.sleep(5)"])
    child.start()
    assert child.poll() is None
    child.stop()
    assert child.poll() is not None
    child.stop()
    time.sleep(0.05)
