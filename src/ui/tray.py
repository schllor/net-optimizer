"""系统托盘图标：后台驻留、快速入口与桌面通知。

托盘不可用时（例如离屏测试环境）所有方法安全降级，不影响主窗口。
"""

import os

from PySide6.QtCore import QObject
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon


def _default_icon():
    """优先使用随包应用图标，其次使用 QApplication 的窗口图标。"""
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("app.ico", "app.png"):
        path = os.path.join(base, "assets", "icons", name)
        if os.path.exists(path):
            icon = QIcon(path)
            if not icon.isNull():
                return icon
    app = QApplication.instance()
    return app.windowIcon() if app is not None else QIcon()


class AppTray(QObject):
    """主窗口的系统托盘代理。"""

    def __init__(self, window, icon=None, parent=None):
        super().__init__(parent or window)
        self.window = window
        self.available = bool(QSystemTrayIcon.isSystemTrayAvailable())
        self._tray = None
        if not self.available:
            return
        tray_icon = icon if isinstance(icon, QIcon) else QIcon()
        if tray_icon.isNull():
            tray_icon = _default_icon()
        if tray_icon.isNull():
            # 没有图标时不要调用 show()，否则 Qt 会报 No Icon set
            self.available = False
            return
        self._tray = QSystemTrayIcon(tray_icon, self)
        self._tray.setToolTip("网络优化助手")
        menu = QMenu()
        menu.addAction("显示主界面", self.show_window)
        menu.addAction("开始体检", self.quick_diagnose)
        menu.addAction("网速测试", self.quick_speed)
        menu.addSeparator()
        menu.addAction("退出", self.quit)
        self.menu = menu
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.show()

    # ---------------------------------------------------------------- 动作
    def show_window(self):
        window = self.window
        if window.isMinimized():
            window.showNormal()
        else:
            window.show()
        window.raise_()
        window.activateWindow()

    def quick_diagnose(self):
        self.show_window()
        starter = getattr(self.window, "_home_start_diagnose", None)
        if callable(starter):
            starter()

    def quick_speed(self):
        self.show_window()
        self.window._switch_page("speed")
        starter = getattr(self.window, "_start_speed_test", None)
        if callable(starter):
            starter()

    def quit(self):
        self.window._force_quit = True
        self.window.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def hide(self):
        if self._tray is not None:
            self._tray.hide()

    # ---------------------------------------------------------------- 通知
    def notify(self, title, message, tone="info", timeout_ms=4000):
        if self._tray is None or not self._tray.isVisible():
            return
        icons = {
            "info": QSystemTrayIcon.Information,
            "ok": QSystemTrayIcon.Information,
            "warn": QSystemTrayIcon.Warning,
            "error": QSystemTrayIcon.Critical,
        }
        self._tray.showMessage(
            str(title), str(message), icons.get(tone, QSystemTrayIcon.Information),
            int(timeout_ms))

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()
