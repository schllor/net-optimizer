"""pyqtgraph 图表提供者：可选构建，缺失时自动回退手绘 AreaChart。"""

from .registry import Provider, register
from .types import CHART, EngineInfo


class PyqtgraphProvider(Provider):
    info = EngineInfo(
        id="pyqtgraph", capability=CHART, name="pyqtgraph",
        origin="bundled", license="MIT", source_url="https://www.pyqtgraph.org/")

    def available(self):
        try:
            import pyqtgraph as pg
        except ImportError:
            return False, "未安装（可选构建）"
        self.info = EngineInfo(
            id="pyqtgraph", capability=CHART, name="pyqtgraph",
            version=str(getattr(pg, "__version__", "") or ""),
            origin="bundled", license="MIT",
            source_url="https://www.pyqtgraph.org/")
        return True, ""

    def create(self, down=None, up=None, parent=None, **_kw):
        from ui.charts.pg import PgAreaChart
        return PgAreaChart(down, up, parent)


register(PyqtgraphProvider())
