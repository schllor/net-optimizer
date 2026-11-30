"""下拉选择回归：弹层不能深底深字，闭合态不能浮在卡片之上。

ComboBox 的弹出列表是独立的顶层窗口，曾经只吃到卡片继承来的深色文字，
背景却沿用深色弹层，选项几乎看不见。这里锁定两点：
调色板按所在表面着色且对比度达标；闭合态的底色是卡内凹槽而非更亮的白块。
"""

import pytest
from PySide6.QtWidgets import QApplication

import core.theme as theme
from ui.kit import Card, ComboBox


@pytest.fixture(autouse=True)
def _restore_dark():
    yield
    theme.apply_scheme("dark")


def _open_combo(card):
    combo = ComboBox(["全部设备", "仅在线", "仅离线"])
    card.add(combo)
    card.show()
    app = QApplication.instance()
    app.processEvents()
    combo.showPopup()
    app.processEvents()
    return combo


@pytest.mark.parametrize("tone", [theme.PAPER_TONE, theme.INK])
def test_popup_palette_follows_surface_and_is_readable(qtapp, tone):
    card = Card(8, 0, tone=tone)
    combo = _open_combo(card)
    try:
        palette = combo.view().palette()
        bg = palette.base().color().name()
        fg = palette.text().color().name()
        selected = palette.highlight().color().name()

        surface = theme.TONES[tone]
        assert bg == surface.raised
        assert fg == surface.fg
        assert theme.contrast_ratio(fg, bg) >= 4.5
        assert theme.contrast_ratio(fg, selected) >= 3.0
    finally:
        combo.hidePopup()
        card.close()


def test_closed_combo_sits_on_card_surface(qtapp):
    card = Card(8, 0)
    combo = ComboBox(["全部设备"])
    card.add(combo)
    card.show()
    QApplication.instance().processEvents()

    inset = theme.TONES[theme.PAPER_TONE].inset
    raised = theme.TONES[theme.PAPER_TONE].raised
    assert f"background-color: {inset}" in combo.styleSheet()
    assert f"background-color: {raised}" not in combo.styleSheet()
    card.close()


def test_light_scheme_popup_keeps_dark_text_on_light_base(qtapp):
    theme.apply_scheme("light")
    card = Card(8, 0)
    combo = _open_combo(card)
    try:
        palette = combo.view().palette()
        fg = palette.text().color().name()
        bg = palette.base().color().name()
        assert fg == theme.TONES[theme.PAPER_TONE].fg
        assert theme.contrast_ratio(fg, bg) >= 4.5
    finally:
        combo.hidePopup()
        card.close()
