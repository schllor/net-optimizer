"""pyqtgraph 版本的 AreaChart：与手绘控件同 API（set_series）。"""

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QVBoxLayout, QWidget

import core.theme as theme


class PgAreaChart(QWidget):
    """可缩放/可悬浮的实时曲线；不启用 OpenGL，避免额外 DLL 依赖。"""

    def __init__(self, down=None, up=None, parent=None):
        super().__init__(parent)
        import pyqtgraph as pg

        self._pg = pg
        self._down = list(down or [])
        self._up = list(up or [])
        self.setMinimumHeight(80)
        self._plot = pg.PlotWidget(self)
        self._plot.setBackground(None)
        self._plot.hideAxis("left")
        self._plot.hideAxis("bottom")
        self._plot.setMenuEnabled(False)
        self._plot.setMouseEnabled(x=False, y=False)
        self._plot.setAntialiasing(True)
        self._plot.setYRange(0.0, 1.0, padding=0)
        self._plot.showGrid(x=False, y=True, alpha=0.08)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._plot)
        self._down_curve = self._plot.plot()
        self._up_curve = self._plot.plot()
        self.set_series(down, up)

    def set_series(self, down=None, up=None):
        if down is not None:
            self._down = list(down)
        if up is not None:
            self._up = list(up)
        self._down_curve.setData(list(range(len(self._down))), self._down)
        self._up_curve.setData(list(range(len(self._up))), self._up)
        self._plot.setXRange(0, max(1, len(self._down) - 1), padding=0)
        self._apply_theme()

    def _apply_theme(self):
        pg = self._pg
        tone = theme.on(self)
        fill = QColor(tone.fg)
        fill.setAlpha(46)
        self._down_curve.setPen(pg.mkPen(QColor(tone.fg), width=1.6))
        self._down_curve.setBrush(pg.mkBrush(fill))
        self._down_curve.setFillLevel(0.0)
        self._up_curve.setPen(pg.mkPen(QColor(tone.ok), width=1.0))
        self._up_curve.setFillLevel(None)

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_theme()
