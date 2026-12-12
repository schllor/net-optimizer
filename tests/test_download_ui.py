"""下载页交互与布局回归：按钮状态、取消中状态、删除任务、长路径不撑宽。"""

import time

from PySide6.QtWidgets import QApplication, QMessageBox


def _pump(times=8):
    app = QApplication.instance()
    for _ in range(times):
        app.processEvents()


class _FakeDownloader:
    def __init__(self, **kwargs):
        self.done_bytes = 0
        self.total_size = 0
        self.percent = 0.0
        self.completed = False
        self.error = None
        self.retries = 0
        self.filename = "file.bin"
        self.filepath = ""
        self.mirror_used = False
        self.mirror_source = None
        self.probed = True
        self._single_mode = False
        self.max_conn = 8
        self.__dict__.update(kwargs)

    def is_paused(self):
        return bool(getattr(self, "paused", False))

    def is_cancelled(self):
        return bool(getattr(self, "cancelled", False))

    def cancel(self):
        self.cancelled = True

    @property
    def active_workers(self):
        return 0

    def lane_snapshot(self, _limit=16):
        return [], 0


class _RunningWorker:
    def __init__(self):
        self.cancelled = False

    def isRunning(self):
        return True

    def cancel(self):
        self.cancelled = True


def _prepare(window):
    window._switch_page("downloader")
    window._dl_finalized = True
    window._dl_cancelling = False
    window._dl_worker = None
    window._dl = None


def test_download_actions_follow_state(window):
    _prepare(window)
    assert window.dl_pause_btn.isHidden()
    assert window.dl_cancel_btn.isHidden()
    assert window.dl_delete_btn.isHidden()

    window._set_dl_controls(True)
    assert not window.dl_pause_btn.isHidden()
    assert not window.dl_cancel_btn.isHidden()
    assert window.dl_pause_btn.text() == "暂停"
    assert window.dl_cancel_btn.text() == "取消"
    assert window.dl_delete_btn.isHidden()

    window._set_pause_button(True)
    assert window.dl_pause_btn.text() == "继续"

    window._set_dl_controls(False)
    assert window.dl_pause_btn.isHidden()


def test_download_start_does_not_check_directory_on_ui_thread(window, monkeypatch):
    import ui.pages.downloader as page
    _prepare(window)
    target = r"Z:\unavailable\downloads"
    window.settings.update({"download_dir": target})
    window.dl_url_edit.setText("https://example.com/file.bin")
    started = []
    monkeypatch.setattr(page.DownloadWorker, "start", lambda self: started.append(self))

    def unexpected_io(*args, **kwargs):
        raise AssertionError("directory access on UI thread")

    monkeypatch.setattr(page.os, "makedirs", unexpected_io)
    window._start_download()
    assert started
    assert window._dl.save_dir == target


def test_cancel_pending_keeps_start_disabled(window):
    _prepare(window)
    worker = _RunningWorker()
    window._dl_worker = worker
    window._dl = _FakeDownloader(cancelled=True)
    window._prev_done = 0.0
    window._prev_t = time.time()
    window._activity_at = time.time()
    window._dl_ema = None

    window._cancel_download()
    assert worker.cancelled is True
    assert window._dl_cancelling is True
    assert window.dl_start_btn.isEnabled() is False

    window._tick_download()
    assert "取消" in window.dl_status.text()
    assert window.dl_start_btn.isEnabled() is False

    window._dl = None
    window._dl_worker = None


def test_completed_long_path_does_not_widen_page(window, tmp_path):
    _prepare(window)
    window.resize(1024, 640)
    window._apply_layout_mode()
    window.show()
    _pump()

    folder = tmp_path / ("很长的保存目录名称" * 8)
    folder.mkdir(parents=True)
    target = folder / ("超长文件名称" * 6 + ".bin")
    target.write_bytes(b"x")
    d = _FakeDownloader(
        completed=True, done_bytes=1024, total_size=1024, percent=100.0,
        filename=target.name, filepath=str(target))
    window._dl = d
    window._dl_finalized = False
    window._on_dl_finished(d)
    _pump()

    assert "…" in window.dl_meta.text()
    assert str(target) in window.dl_meta.toolTip()
    assert not window.dl_delete_btn.isHidden()
    assert not window.dl_open_file_btn.isHidden()
    scroll = window.page_views["downloader"].scroll
    assert scroll.horizontalScrollBar().maximum() == 0

    window._dl = None


def test_delete_task_can_remove_file_and_resume_state(window, tmp_path,
                                                      monkeypatch):
    _prepare(window)
    target = tmp_path / "part.bin"
    target.write_bytes(b"partial")
    state = tmp_path / "part.bin.netmeta.json"
    state.write_text("{}")
    window._dl = _FakeDownloader(filepath=str(target))
    window._dl_finalized = True
    window._dl_worker = None

    def exec_checked(box):
        box.checkBox().setChecked(True)
        return QMessageBox.Ok

    monkeypatch.setattr(QMessageBox, "exec", exec_checked)
    window._delete_download_task()

    assert window._dl is None
    assert not target.exists()
    assert not state.exists()
    assert window.dl_delete_btn.isHidden()


def test_eta_hides_absurd_values(window):
    _prepare(window)
    assert window._fmt_eta(2_000_000_000) == "--:--"
    assert window._fmt_eta(65) == "01:05"
