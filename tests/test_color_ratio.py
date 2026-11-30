"""黑白配比回归：窗口像素级统计黑 / 白 / 灰 / 点缀的占比。

目标（1280×800）：黑 ≈ 50%、白 ≈ 40%，其余为灰阶文字与语义色。
分类阈值与算法在 core.theme.classify_pixel，与 artifacts/measure.py 共用。
"""

import collections

import pytest
from PySide6.QtGui import QImage

from core import theme


def test_ratio_targets_are_declared():
    assert theme.RATIO_BLACK == pytest.approx(0.50, abs=0.01)
    assert theme.RATIO_WHITE == pytest.approx(0.40, abs=0.01)


def test_classify_pixel_buckets():
    # 近黑画布 / 纸白卡片 / 中灰 / 带色语义
    assert theme.classify_pixel(6, 6, 6) == "black"
    assert theme.classify_pixel(244, 244, 244) == "white"
    assert theme.classify_pixel(140, 140, 140) == "gray"
    assert theme.classify_pixel(139, 255, 209) == "accent"
    # 半透明白叠黑（发丝线）仍算黑面像素
    assert theme.classify_pixel(20, 20, 20) == "black"


def test_ash_tone_meets_readable_contrast():
    ash = theme.TONES[theme.ASH]
    for name in ("fg", "fg2"):
        assert theme.contrast_ratio(getattr(ash, name), ash.bg) >= 4.5
    # 主操作块与文字
    assert theme.contrast_ratio(ash.on_fg, ash.on_bg) >= 4.5


def _surface_shares(window):
    image = window.grab().toImage()
    image = image.convertToFormat(QImage.Format_RGB32)
    raw = bytes(image.constBits())
    blues, greens, reds = raw[0::4], raw[1::4], raw[2::4]
    counts = collections.Counter(
        theme.classify_pixel(r, g, b)
        for r, g, b in zip(reds, greens, blues))
    total = max(1, sum(counts.values()))
    return {key: counts.get(key, 0) / total
            for key in ("black", "white", "gray", "accent")}


def test_home_page_hits_black_white_budget(window):
    window._switch_page("home")
    # 离屏屏幕可能把窗口钳制到 1024 宽（compact 模式），恢复默认尺寸再统计
    window.resize(1280, 800)
    window._apply_layout_mode()
    window.show()
    window.activateWindow()
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    for _ in range(8):
        app.processEvents()
    shares = _surface_shares(window)
    # 黑 ≈ 50%（±6），白 ≈ 40%（±8），点缀（语义色）压在 5% 以内
    assert 0.44 <= shares["black"] <= 0.56, shares
    assert 0.32 <= shares["white"] <= 0.48, shares
    assert shares["accent"] <= 0.05, shares


def test_light_scheme_is_dominant_light(window):
    """浅色外观：画面以浅色为主，黑面只保留少量深色块。"""
    assert window.apply_appearance("light") is True
    window._switch_page("home")
    window.resize(1280, 800)
    window._apply_layout_mode()
    window.show()
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    for _ in range(8):
        app.processEvents()
    shares = _surface_shares(window)
    assert theme.current_scheme() == "light"
    assert shares["white"] >= 0.85, shares
    assert shares["black"] <= 0.08, shares
    assert shares["accent"] <= 0.05, shares
