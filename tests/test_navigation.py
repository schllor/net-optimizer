"""导航持久化、快捷键与托盘降级。"""

from ui.shell import PAGE_ORDER


def test_last_page_is_persisted_on_switch(window):
    window._switch_page("wifi")
    assert window.settings.get("last_page") == "wifi"
    window._switch_page("diagnose")
    assert window.settings.get("last_page") == "diagnose"


def test_shortcuts_cover_all_pages(window):
    sequences = {shortcut.key().toString() for shortcut in window._shortcuts}
    for index in range(len(PAGE_ORDER)):
        expected = "Ctrl+0" if index == 9 else f"Ctrl+{index + 1}"
        assert expected in sequences
    assert "F5" in sequences
    assert sequences & {"Escape", "Esc"}
    assert "Ctrl+," in sequences


def test_tray_unavailable_degrades_safely(window):
    # 离屏测试环境通常没有系统托盘；对象存在时也应标记为不可用
    tray = getattr(window, "_tray", None)
    if tray is not None:
        assert tray.available is False
    window._notify_desktop("标题", "内容", "info")
    window._apply_tray_settings()
    assert window._should_hide_to_tray() is False


def test_status_bar_lives_in_bottom_strip(window):
    assert window.status_bar.isHidden() is False
    assert window.status_bar.parent() is not None
