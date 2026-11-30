"""布局对齐回归：设置行等高、长文件名不撑破页面。"""

from PySide6.QtWidgets import QApplication, QWidget

import core.theme as theme


def _pump(app, times=6):
    for _ in range(times):
        app.processEvents()


def test_setting_rows_share_height(window):
    window._switch_page("settings")
    window.resize(1280, 800)
    window._apply_layout_mode()
    window.show()
    app = QApplication.instance()
    _pump(app, 8)

    rows = [widget for widget in window.settings_page.findChildren(QWidget)
            if widget.minimumHeight() == theme.ROW_MIN_HEIGHT]
    assert len(rows) >= 8, len(rows)
    heights = {row.height() for row in rows}
    assert max(heights) - min(heights) <= 1, heights
    scroll = window.page_views["settings"].scroll
    assert scroll.horizontalScrollBar().maximum() == 0


def test_long_download_filename_does_not_add_horizontal_scroll(window):
    window._switch_page("downloader")
    window.resize(1024, 640)
    window._apply_layout_mode()
    window.show()
    app = QApplication.instance()
    _pump(app, 8)

    long_name = ("超长文件名称-" * 12) + ".iso"
    window.dl_file_label.setText(window._elide_filename(long_name))
    window.dl_file_label.setToolTip(long_name)
    _pump(app, 6)

    assert len(window.dl_file_label.text()) <= 46
    scroll = window.page_views["downloader"].scroll
    assert scroll.horizontalScrollBar().maximum() == 0
