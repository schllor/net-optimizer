"""轻量 Toast：底部居中的非阻塞反馈条。

不进入布局，直接作为内容区的子控件悬浮；3 秒后淡出，窗口缩放时重新定位。
"""

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPropertyAnimation, Qt, QTimer,
)
from PySide6.QtWidgets import (
    QFrame, QGraphicsOpacityEffect, QLabel, QVBoxLayout,
)

import core.theme as theme


class Toast(QFrame):
    """单例式反馈条；同一父控件下重复调用会复用同一个实例。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setObjectName("appToast")
        self.setStyleSheet(
            f"QFrame#appToast {{ background-color: {theme.ACCENT_LIGHT};"
            f" border: 1px solid {theme.LINE_STRONG}; border-radius: 10px; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setStyleSheet(
            f"color: {theme.TEXT_MAIN}; background: transparent;"
            f" font-size: {theme.text_size(11)}px;")
        layout.addWidget(self.label)
        self.hide()

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(180)
        self._fade.setEasingCurve(QEasingCurve.InQuad)
        self._fade.finished.connect(self._on_fade_done)
        self._fading = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        parent.installEventFilter(self)

    def eventFilter(self, obj, event):
        if (obj is self.parentWidget() and event.type() == QEvent.Resize
                and self.isVisible()):
            self.reposition()
        return False

    def show_message(self, text, tone="info", duration_ms=2800):
        self._fade.stop()
        self._fading = False
        self._effect.setOpacity(1.0)
        self.label.setText(str(text))
        color = {
            "ok": theme.MINT,
            "warn": theme.WARNING,
            "error": theme.ERROR,
            "info": theme.TEXT_MAIN,
        }.get(tone, theme.TEXT_MAIN)
        self.label.setStyleSheet(
            f"color: {color}; background: transparent;"
            f" font-size: {theme.text_size(11)}px;")
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        # 错误/警告停留更久，避免用户还没读完就消失
        if tone in ("error", "warn"):
            duration_ms = max(int(duration_ms), 4500)
        self._timer.start(int(duration_ms))

    def reposition(self):
        parent = self.parentWidget()
        if parent is None:
            return
        max_width = max(180, parent.width() - 48)
        hint = self.label.sizeHint().width() + 34
        width = min(max(hint, 160), max_width)
        self.setFixedWidth(width)
        self.label.setFixedWidth(max(120, width - 32))
        self.adjustSize()
        x = (parent.width() - self.width()) // 2
        y = max(12, parent.height() - self.height() - 24)
        self.move(x, y)

    def _fade_out(self):
        if self._fading:
            return
        self._fading = True
        self._fade.stop()
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _on_fade_done(self):
        self._fading = False
        self.hide()
        self._effect.setOpacity(1.0)


def notify(parent_widget, text, tone="info", duration_ms=2800):
    """在给定内容区显示一条反馈；父控件不存在时安全返回。"""
    if parent_widget is None:
        return None
    toast = getattr(parent_widget, "_app_toast", None)
    if toast is None:
        toast = Toast(parent_widget)
        parent_widget._app_toast = toast
    toast.show_message(text, tone, duration_ms)
    return toast
