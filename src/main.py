"""
网络优化助手 - 主程序入口
基于PySide6 (Qt) 构建，面向新手小白的网络优化工具
"""

import sys
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon
from ui.main_window import MainWindow
from core.version import __version__, APP_NAME

# 打包后字体等资源被解压到临时目录（sys._MEIPASS）；源码运行时在本文件目录
_RESOURCE_BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))

# 常见中文系统字体，按优先级挑选可用的
_CJK_FONT_CANDIDATES = [
    "Microsoft YaHei UI", "Microsoft YaHei", "SimHei",
    "PingFang SC", "Noto Sans CJK SC", "Noto Sans SC",
    "Source Han Sans SC", "WenQuanYi Micro Hei",
]


def _setup_font(app):
    """设置中文字体。

    1) 优先注册随 EXE 打包的黑体（simhei.ttf），保证在没有任何中文字体的
       电脑上也能正常显示中文，而不是显示成"方块/框形文字"。
    2) 若系统里存在更美观的中文字体（如微软雅黑），则优先使用系统字体。
    """
    bundled = None
    try:
        font_path = os.path.join(
            _RESOURCE_BASE, "assets", "fonts", "simhei.ttf")
        if os.path.exists(font_path):
            fid = QFontDatabase.addApplicationFont(font_path)
            families = QFontDatabase.applicationFontFamilies(fid)
            if families:
                bundled = families[0]
    except Exception:
        bundled = None

    for family in _CJK_FONT_CANDIDATES:
        if family in QFontDatabase.families():
            app.setFont(QFont(family, 10))
            return
    if bundled:
        app.setFont(QFont(bundled, 10))


def _setup_icon(app):
    """设置窗口图标；资源缺失时保持 Qt 默认图标。"""
    icon_path = os.path.join(_RESOURCE_BASE, "assets", "icons", "app.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))


def _install_excepthook():
    """把 GUI 槽里的未捕获异常写入日志，并在界面上给一条提示。"""
    import traceback
    from core.logger import get_logger

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            get_logger().error("未捕获异常:\n%s", detail)
        except Exception:
            pass
        app = QApplication.instance()
        window = getattr(app, "_main_window", None) if app is not None else None
        notifier = getattr(window, "_notify", None)
        if callable(notifier):
            try:
                notifier(f"操作失败：{exc}", "error", 6000)
            except Exception:
                pass

    sys.excepthook = hook


def main():
    """主函数"""
    # 125%/150% 等非整数缩放下保留真实比例，避免界面文字发虚或被截断
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)

    # 设置应用样式
    app.setStyle("Fusion")
    _setup_font(app)
    _setup_icon(app)
    _install_excepthook()

    # 只注册引擎，不探测、不启动外部进程；保持启动时间不变。
    try:
        from core.engines import bootstrap
        bootstrap()
    except Exception:  # noqa: BLE001 - 引擎层失败不能阻止程序启动
        pass

    window = MainWindow()
    app._main_window = window
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
