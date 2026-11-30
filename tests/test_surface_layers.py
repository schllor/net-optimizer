"""表面层级回归：卡内的文字 / 统计格必须和卡面同层，不能是更亮的浮框。

MiniGrid 的格子曾经沿用 raised 面（纸白卡上更白、黑卡上更亮），
一整块文字就像悬浮在卡片之上；禁用主按钮也曾用整块浅灰底。
这里锁定：格子取卡面底色，只留 1px 发丝分隔；禁用按钮改为描边。
"""

import pytest
from PySide6.QtWidgets import QApplication

import core.theme as theme
from ui.kit import Card, MiniGrid, primary_button


@pytest.fixture(autouse=True)
def _restore_dark():
    yield
    theme.apply_scheme("dark")


def _pump(app, times=6):
    for _ in range(times):
        app.processEvents()


def test_minigrid_cells_share_card_surface(qtapp):
    card = Card(8, 0)
    grid = MiniGrid([("记录总数", "0", "条", theme.TEXT_MAIN)], 1)
    card.add(grid)
    card.show()
    _pump(qtapp)

    paper = theme.TONES[theme.PAPER_TONE]
    cell_css = grid._cells[0].styleSheet()
    assert f"background-color: {paper.bg}" in cell_css
    assert f"background-color: {paper.raised}" not in cell_css
    assert grid._applied_tone == theme.PAPER_TONE
    card.close()


def test_speed_and_wifi_stats_follow_card_surface(window):
    window._switch_page("speed")
    window._refresh_speed_quality({})
    _pump(QApplication.instance())
    grid = window._speed_quality_grid
    paper = theme.TONES[theme.PAPER_TONE]
    assert grid._applied_tone == theme.PAPER_TONE
    assert f"background-color: {paper.bg}" in grid._cells[0].styleSheet()

    window._switch_page("wifi")
    window._refresh_wifi_grid({})
    _pump(QApplication.instance())
    wifi_grid = window._wifi_grid_layout.itemAt(0).widget()
    assert isinstance(wifi_grid, MiniGrid)
    assert wifi_grid._applied_tone == theme.PAPER_TONE
    assert f"background-color: {paper.bg}" in wifi_grid._cells[0].styleSheet()


def test_disabled_primary_on_paper_card_is_outlined(qtapp):
    card = Card(8, 0)
    button = primary_button("一键修复")
    button.setEnabled(False)
    card.add(button)
    card.show()
    _pump(qtapp)

    qss = button.styleSheet()
    assert "QPushButton:disabled { background-color: transparent;" in qss
    assert theme.TONES[theme.PAPER_TONE].disabled_bg not in qss
    card.close()


def test_tinted_containers_scope_qss_to_themselves(qtapp):
    """容器样式必须带 #objectName，别让 QLabel（QFrame 子类）继承出小方框。"""
    from ui.kit import Avatar, Hint, IconButton, Pill, Segmented

    widgets = (
        Pill("始终启用", "ok"),
        Hint("修复期间网络会短暂中断"),
        Avatar("wifi"),
        IconButton("check"),
        Segmented(["深色", "浅色"]),
        MiniGrid([("记录总数", "0", "条", theme.TEXT_MAIN)], 1),
    )
    for widget in widgets:
        qss = widget.styleSheet()
        assert "QFrame#" in qss, type(widget).__name__
        assert "QFrame {" not in qss, (type(widget).__name__, qss)
        assert "{{" not in qss and "}}" not in qss, type(widget).__name__


def test_combo_popup_container_qss_is_valid(qtapp):
    from ui.kit import ComboBox

    card = Card(8, 0)
    combo = ComboBox(["全部设备", "仅在线"])
    card.add(combo)
    card.show()
    _pump(qtapp)
    combo.showPopup()
    _pump(qtapp)
    container = combo.view().parentWidget()
    qss = container.styleSheet()
    assert "QFrame#kitComboPopup" in qss
    assert "{{" not in qss and "}}" not in qss
    combo.hidePopup()
    card.close()


def test_pages_have_no_unscoped_qframe_rules(window):
    """整窗扫描：任何 QFrame 样式都必须限定对象名，避免漏到文字标签上。"""
    from PySide6.QtWidgets import QWidget

    from ui.shell import PAGE_ORDER

    for page in PAGE_ORDER:
        window._switch_page(page)
        _pump(QApplication.instance(), 4)
    offenders = []
    for widget in window.findChildren(QWidget):
        qss = widget.styleSheet()
        if "QFrame {" in qss or "QFrame{" in qss:
            offenders.append(
                (type(widget).__name__, widget.objectName(), qss[:60]))
        if "{{" in qss or "}}" in qss:
            offenders.append(
                ("brace", type(widget).__name__, widget.objectName()))
    assert offenders == []

