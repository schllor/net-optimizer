"""图表提供者契约：页面只依赖 set_series，不关心底层是手绘还是 pyqtgraph。"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class SeriesChart(Protocol):
    """趋势图的最小接口。

    实现可以是任意 QWidget；`down` 为主序列，`up` 为可选的副序列，
    取值约定为 0–1 的归一化比例（与页面现有数据一致）。
    """

    def set_series(self, down=None, up=None):
        ...
