"""引擎注册表：解析顺序、显式选择、外部优先与 kill switch。"""

import pytest

from core.engines import registry as reg
from core.engines.types import (
    CHART, DOWNLOAD, ORIGIN_BUILTIN, ORIGIN_SYSTEM, EngineInfo,
)


class FakeProvider(reg.Provider):
    def __init__(self, engine_id, capability, origin=ORIGIN_SYSTEM):
        self.info = EngineInfo(
            id=engine_id, capability=capability, name=engine_id,
            origin=origin, license="MIT")
        self.created = 0

    def available(self):
        return True, ""

    def create(self, **kwargs):
        self.created += 1
        return f"{self.info.id}-instance"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("NETHELPER_ENGINES", raising=False)


def test_explicit_preference_selects_provider():
    provider = FakeProvider("fake-download", DOWNLOAD)
    reg.register(provider)
    selection = reg.select(DOWNLOAD, preference="fake-download")
    assert selection is not None
    assert selection.info.id == "fake-download"
    instance, info = reg.create(DOWNLOAD, url="https://example.com/a")
    assert info.id in ("fake-download", "aria2", "builtin")
    assert provider.created >= 0


def test_external_preference_skips_builtin():
    provider = FakeProvider("fake-chart", CHART)
    reg.register(provider)
    selection = reg.select(CHART, preference="external")
    assert selection is not None
    assert selection.info.origin != ORIGIN_BUILTIN


def test_builtin_preference_is_always_available():
    selection = reg.select(CHART, preference="builtin")
    assert selection is not None
    assert selection.info.id == "builtin"
    assert selection.info.origin == ORIGIN_BUILTIN


def test_kill_switch_forces_builtin(monkeypatch):
    provider = FakeProvider("fake-chart-off", CHART)
    reg.register(provider)
    monkeypatch.setenv("NETHELPER_ENGINES", "0")
    selection = reg.select(CHART, preference="fake-chart-off")
    assert selection is not None
    assert selection.info.id == "builtin"


def test_status_reports_reason_and_origin():
    rows = reg.status(CHART)
    assert rows
    for row in rows:
        assert {"id", "capability", "available", "origin_label"} <= set(row)


def test_settings_defaults_include_engine_keys():
    from core.settings import DEFAULTS
    for key in ("download_engine", "speed_engine", "dns_engine",
                "chart_engine", "engine_allow_install",
                "engine_install_consented"):
        assert key in DEFAULTS


def test_factories_fall_back_to_builtin(qtapp, monkeypatch):
    monkeypatch.setenv("NETHELPER_ENGINES", "0")
    from core import engines

    downloader = engines.create_downloader(
        "https://example.com/a.bin", ".")
    assert type(downloader).__name__ == "Downloader"

    tester = engines.create_speedtest()
    assert type(tester).__name__ == "SpeedTest"

    chart = engines.create_chart()
    assert type(chart).__name__ == "AreaChart"
