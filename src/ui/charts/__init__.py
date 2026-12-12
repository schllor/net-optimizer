"""图表提供者包：pyqtgraph 为可选依赖，缺失时由 engines 回退手绘。"""

from .base import SeriesChart

__all__ = ["SeriesChart"]
