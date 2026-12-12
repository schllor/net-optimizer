"""图表契约：手绘与 pyqtgraph 都必须满足 SeriesChart。"""

import pytest

from ui.charts.base import SeriesChart
from ui.charts.painter import AreaChart


def test_kit_area_chart_is_reexport():
    from ui.kit import AreaChart as KitAreaChart

    assert KitAreaChart is AreaChart


def test_painter_chart_satisfies_contract(qtapp):
    chart = AreaChart([0.1, 0.5], [0.2])
    assert isinstance(chart, SeriesChart)
    chart.set_series([0.2, 0.4], [0.1])
    assert chart is not None


def test_pyqtgraph_provider_satisfies_contract(qtapp):
    pytest.importorskip("pyqtgraph")
    from core.engines.chart_provider import PyqtgraphProvider

    provider = PyqtgraphProvider()
    ok, _reason = provider.available()
    assert ok is True
    chart = provider.create([0.1, 0.5], [0.2])
    assert isinstance(chart, SeriesChart)
    chart.set_series([0.2, 0.4], [0.1])
