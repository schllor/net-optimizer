"""内置引擎：把现有实现包装成注册表里的最后兜底。

内置引擎永远可用，且不依赖任何外部二进制；外部引擎全部失败时，
行为与改造前完全一致。
"""

from .registry import Provider, register
from .types import (
    CHART, DNS, DOWNLOAD, ORIGIN_BUILTIN, SPEEDTEST, EngineInfo,
)


class BuiltinDownload(Provider):
    info = EngineInfo(
        id="builtin", capability=DOWNLOAD, name="内置下载器",
        origin=ORIGIN_BUILTIN, license="MIT")

    def create(self, url, save_dir, max_workers=None, mirror=False, **_kw):
        from core.downloader import Downloader
        return Downloader(url, save_dir, max_workers=max_workers, mirror=mirror)


class BuiltinSpeedTest(Provider):
    info = EngineInfo(
        id="builtin", capability=SPEEDTEST, name="内置测速",
        origin=ORIGIN_BUILTIN, license="MIT")

    def create(self, config=None, **_kw):
        from core.speed_test import SpeedTest
        return SpeedTest(config=config)


class BuiltinDNS(Provider):
    info = EngineInfo(
        id="builtin", capability=DNS, name="内置 DNS 探测",
        origin=ORIGIN_BUILTIN, license="MIT")

    def create(self, **_kw):
        return None


class BuiltinChart(Provider):
    info = EngineInfo(
        id="builtin", capability=CHART, name="手绘图表",
        origin=ORIGIN_BUILTIN, license="MIT")

    def create(self, down=None, up=None, parent=None, **_kw):
        from ui.kit import AreaChart
        return AreaChart(down, up, parent)


register(BuiltinDownload())
register(BuiltinSpeedTest())
register(BuiltinDNS())
register(BuiltinChart())
