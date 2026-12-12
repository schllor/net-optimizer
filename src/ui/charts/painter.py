"""手绘 AreaChart：不依赖 numpy / pyqtgraph，作为默认图表实现。"""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

import core.theme as theme


class AreaChart(QWidget):
    """吞吐 / 速度折线图：极淡网格 + 墨色面积线 + 语义绿副线。"""

    def __init__(self, down=None, up=None, parent=None):
        super().__init__(parent)
        self._down = list(down or [])
        self._up = list(up or [])
        self.setMinimumHeight(80)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_series(self, down=None, up=None):
        if down is not None:
            self._down = list(down)
        if up is not None:
            self._up = list(up)
        self.update()

    @staticmethod
    def _points(values, width, height):
        if not values:
            return []
        top, bottom = 4.0, height - 4.0
        step = width / max(1, len(values) - 1)
        return [(index * step, bottom - value * (bottom - top))
                for index, value in enumerate(values)]

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())

        painter.setPen(QPen(QColor(tone.grid), 1))
        for i in range(1, 5):
            y = h * i / 5.0
            painter.drawLine(QPointF(0, y), QPointF(w, y))

        if self._down:
            points = self._points(self._down, w, h)
            path = QPainterPath(QPointF(0, h))
            for x, y in points:
                path.lineTo(x, y)
            path.lineTo(w, h)
            path.closeSubpath()
            top_color = QColor(tone.fg)
            top_color.setAlpha(46)
            bottom_color = QColor(tone.fg)
            bottom_color.setAlpha(0)
            gradient = QLinearGradient(0, 0, 0, h)
            gradient.setColorAt(0.0, top_color)
            gradient.setColorAt(1.0, bottom_color)
            painter.setPen(Qt.NoPen)
            painter.setBrush(gradient)
            painter.drawPath(path)

            line = QPainterPath()
            line.moveTo(*points[0])
            for x, y in points[1:]:
                line.lineTo(x, y)
            painter.setPen(QPen(QColor(tone.fg), 1.6))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(line)

            last_x, last_y = points[-1]
            halo = QColor(tone.fg)
            halo.setAlpha(26)
            painter.setPen(Qt.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(last_x, last_y), 8, 8)
            painter.setBrush(QColor(tone.fg))
            painter.drawEllipse(QPointF(last_x, last_y), 3, 3)

        if self._up:
            points = self._points(self._up, w, h)
            line = QPainterPath()
            line.moveTo(*points[0])
            for x, y in points[1:]:
                line.lineTo(x, y)
            up_color = QColor(tone.ok)
            up_color.setAlpha(204)
            painter.setPen(QPen(up_color, 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(line)
        painter.end()
