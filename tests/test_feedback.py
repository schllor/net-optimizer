"""全局反馈：状态条可见、worker 失败/取消语义、Toast 换行。"""

import core.theme as theme
from ui.kit import Pill
from ui.workers import TaskWorker


def test_status_bar_is_visible_and_tinted(window):
    assert window.status_bar.isHidden() is False
    window._set_status("下载失败", "error", 50)
    assert window.status_bar.text() == "下载失败"
    assert theme.ERROR in window.status_bar.styleSheet()
    assert window.status_bar.toolTip() == "下载失败"

    window._reset_status()
    assert window.status_bar.text() == "网络就绪"
    assert window.status_bar.toolTip() == ""


def test_worker_failure_message_is_recorded(window):
    class Boom(TaskWorker):
        def execute(self):
            raise RuntimeError("boom")

    worker = Boom()
    worker.run()
    assert worker.error_message == "boom"
    assert worker.was_cancelled is False


def test_worker_cancelled_before_start_does_not_execute(window):
    calls = []

    class Slow(TaskWorker):
        def execute(self):
            calls.append(1)
            return {"ok": True}

    worker = Slow()
    worker.cancel()
    worker.run()
    assert worker.was_cancelled is True
    assert calls == []


def test_toast_wraps_long_message(window):
    toast = window._notify("很长的错误信息 " * 20, "error")
    assert toast is not None
    assert toast.label.wordWrap() is True
    assert toast.width() <= window.content_widget.width()


def test_pill_tone_can_change_at_runtime():
    pill = Pill("待检测", "dim")
    pill.set_tone("error")
    assert theme.ERROR in pill._label.styleSheet()
    pill.set_tone("ok")
    assert theme.MINT in pill._label.styleSheet()
