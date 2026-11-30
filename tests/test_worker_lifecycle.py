"""任务生命周期回归：worker 释放后页面守卫不应抛异常。"""

from types import SimpleNamespace

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from ui.workers import worker_running


class _StubWorker(SimpleNamespace):
    def isRunning(self):
        return False


def test_worker_running_handles_none_and_deleted_objects(app):
    assert worker_running(None) is False
    obj = QObject()
    obj.deleteLater()
    app.sendPostedEvents(None, 0)  # DeferredDelete
    app.processEvents()
    assert worker_running(obj) is False


def test_page_done_handlers_clear_worker_reference(app, window):
    window._wifi_check_worker = _StubWorker(was_cancelled=True, error_message="")
    window._on_wifi_finished(None)
    assert window._wifi_check_worker is None

    window._dns_test_worker = _StubWorker(was_cancelled=True, error_message="")
    window._on_dns_finished(None)
    assert window._dns_test_worker is None

    window._diag_worker = _StubWorker(was_cancelled=True, error_message="")
    window._on_diag_finished(None)
    assert window._diag_worker is None

    window._dev_worker = _StubWorker(was_cancelled=False, error_message="boom")
    window._on_devices_scanned(None)
    assert window._dev_worker is None

    window._speed_worker = _StubWorker(was_cancelled=True, error_message="")
    window._on_speed_finished(None)
    assert window._speed_worker is None


def test_second_start_guard_uses_safe_helper(window):
    """即使页面残留一个已销毁 worker，守卫也只返回 False，不抛异常。"""
    from PySide6.QtCore import QObject

    stale = QObject()
    stale.deleteLater()
    QApplication.instance().processEvents()
    window._wifi_check_worker = stale
    # 直接调用内部守卫逻辑：不应抛 RuntimeError
    assert worker_running(window._wifi_check_worker) is False
