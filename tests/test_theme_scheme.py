"""双主题（深色 / 浅色 / 跟随系统）回归测试。"""

import pytest

import core.theme as theme


@pytest.fixture(autouse=True)
def _restore_dark():
    yield
    theme.apply_scheme("dark")


def test_light_scheme_flips_tokens_and_tones():
    assert theme.current_scheme() == "dark"
    assert theme.TEXT_MAIN.lower() == "#f3f3f3"

    assert theme.apply_scheme("light") == "light"
    assert theme.current_scheme() == "light"
    assert theme.TEXT_MAIN == "#121212"
    assert theme.PAPER == "#121212"
    assert theme.ACCENT == "#111111"
    assert theme.TONES[theme.INK].bg == "#ececea"
    assert theme.TONES[theme.PAPER_TONE].bg == "#ffffff"

    assert theme.apply_scheme("dark") == "dark"
    assert theme.TEXT_MAIN.lower() == "#f3f3f3"
    assert theme.TONES[theme.INK].bg == theme.VOID


def test_light_scheme_meets_readable_contrast():
    theme.apply_scheme("light")
    for name in ("TEXT_MAIN", "TEXT_2", "TEXT_3", "TEXT_4"):
        assert theme.contrast_ratio(getattr(theme, name),
                                    theme.BG_MAIN) >= 4.5, name
    for name in ("TEXT_MAIN", "TEXT_2", "TEXT_3"):
        assert theme.contrast_ratio(getattr(theme, name),
                                    theme.TONES[theme.PAPER_TONE].bg) >= 4.5


def test_light_tokens_flow_through_tone_resolution():
    theme.apply_scheme("light")
    paper = theme.TONES[theme.PAPER_TONE]
    assert theme.resolve(theme.TEXT_MAIN, theme.PAPER_TONE) == paper.fg
    assert theme.resolve(theme.MINT, theme.PAPER_TONE) == paper.ok
    assert theme.translate_qss(f"color: {theme.TEXT_3};",
                               theme.PAPER_TONE) == f"color: {paper.fg3};"


def test_system_preference_uses_detection(monkeypatch):
    monkeypatch.setattr(theme, "system_uses_light", lambda: True)
    assert theme.resolve_preference("system") == "light"
    monkeypatch.setattr(theme, "system_uses_light", lambda: False)
    assert theme.resolve_preference("system") == "dark"


def test_unknown_preference_falls_back_to_dark():
    assert theme.apply_scheme("sepia") == "dark"
    assert theme.current_scheme() == "dark"


def test_window_rebuild_keeps_current_page(window):
    window._switch_page("speed")
    assert window.current_page_key == "speed"
    geometry = (window.width(), window.height())

    assert window.apply_appearance("light") is True
    assert theme.current_scheme() == "light"
    assert window.current_page_key == "speed"
    assert (window.width(), window.height()) == geometry
    # 新页面的控件存在且分段选择器回填为「浅色」
    assert window.set_appearance.current() == 1

    assert window.apply_appearance("dark") is True
    assert theme.current_scheme() == "dark"
    assert window.current_page_key == "speed"
    assert window.set_appearance.current() == 0


def test_appearance_rejected_while_task_running(window, monkeypatch):
    class Running:
        def isRunning(self):
            return True

    window._workers = [Running()]
    assert window.apply_appearance("light") is False
    assert theme.current_scheme() == "dark"
    window._workers = []
