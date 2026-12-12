"""
主窗口 - 网络优化助手

窗口骨架、导航与后台任务调度保留在此；各功能页面位于 ui/pages/，
工作线程位于 ui/workers.py，公共配色位于 ui/common.py。
"""

from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
from PySide6.QtCore import Qt, QEvent, QTimer, QByteArray
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut

from core.diagnostic import NetworkDiagnostic
from core.repair import NetworkRepair, relaunch_as_admin
from core.speed_test import SpeedTest
from core.dns_optimizer import DNSOptimizer
from core.wifi_check import WiFiChecker
from core.cache import CacheManager
from core.cmd_utils import IS_WINDOWS
from core.logger import get_logger
from core.settings import Settings, apply_runtime
from core.traffic_monitor import TrafficMonitor
from core.version import __version__
import core.theme as theme
from ui.kit import PageHead
from ui.responsive import ResponsiveColumns, mode_for
from ui.shell import ShellMixin, PAGE_ORDER
from ui.state import AppState
from ui.titlebar import WindowGrip
from ui.workers import (
    NetSnapshotWorker, TrafficSampler, DnsCurrentWorker, worker_running,
)
from ui.pages import (
    HomePageMixin, DiagnosePageMixin, RepairPageMixin, SpeedPageMixin,
    DnsPageMixin, DevicesPageMixin, WifiPageMixin, DownloaderPageMixin,
    HistoryPageMixin, SettingsPageMixin,
)

_TASK_LABELS = {
    "DiagnosticWorker": "网络诊断",
    "RepairWorker": "一键修复",
    "SpeedTestWorker": "网速测试",
    "DnsTestWorker": "DNS 测试",
    "DnsApplyWorker": "DNS 应用",
    "DnsRestoreWorker": "DNS 恢复",
    "WifiCheckWorker": "Wi-Fi 检测",
    "WifiScanWorker": "Wi-Fi 扫描",
    "WifiDiagWorker": "诊断信息收集",
    "DeviceScanWorker": "局域网扫描",
    "DownloadWorker": "文件下载",
    "EngineInstallWorker": "引擎安装",
}

# 这些是轻量读取任务，不点亮顶部进度条/不弹完成通知
_QUIET_WORKERS = (NetSnapshotWorker, DnsCurrentWorker)


class MainWindow(ShellMixin, HomePageMixin, DiagnosePageMixin, RepairPageMixin,
                  SpeedPageMixin, DnsPageMixin, DevicesPageMixin, WifiPageMixin,
                  DownloaderPageMixin, HistoryPageMixin, SettingsPageMixin,
                  QMainWindow):
    """主窗口：负责整体布局、页面导航与后台任务的生命周期。"""

    def __init__(self):
        super().__init__()
        # 系统标题栏是浅色的，压在深色界面上会多出一条白条；
        # 改为无边框窗口 + ui/titlebar.py 的自绘标题栏
        self.setWindowFlags(
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint
            | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint
            | Qt.WindowCloseButtonHint)
        self.setWindowTitle(f"网络优化助手 v{__version__}")
        self.setMinimumSize(1024, 640)
        self.resize(1280, 800)

        # 用户设置：文件缺失/损坏时回退默认值，不影响启动
        self.settings = Settings()
        apply_runtime(self.settings)
        # 外观必须在搭建任何页面之前生效：页面在构建时读取主题令牌
        self.appearance = theme.apply_scheme(
            self.settings.get("appearance", "dark"))

        # 初始化核心模块
        self.diagnostic = NetworkDiagnostic()
        self.repair = NetworkRepair()
        self.speed_test = SpeedTest()
        self.dns_optimizer = DNSOptimizer()
        self.wifi_checker = WiFiChecker()
        self.cache = CacheManager()
        self._apply_history_limit()
        self._apply_history_retention()
        self.traffic = TrafficMonitor(
            include_vpn=bool(self.settings.get_bool("traffic_include_vpn", False)))
        self.state = AppState(self.cache)
        self.state.save_failed.connect(self._on_history_save_failed)
        self.state.online_changed.connect(self._on_online_changed)

        # 实时网速：后台线程每秒采样，避免在 GUI 线程执行 ctypes/IP Helper
        self.net_sampler = TrafficSampler(self.traffic)
        self.net_sampler.rates.connect(self._apply_net_rates)
        self.net_sampler.start()

        # 网络快照：启动后异步采集，之后每 30 秒刷新一次
        self._snapshot_worker = None
        self._snapshot_timer = QTimer(self)
        self._snapshot_timer.setInterval(30_000)
        self._snapshot_timer.timeout.connect(self._refresh_snapshot)
        self._snapshot_timer.start()

        # 运行日志
        self.logger = get_logger()
        self.logger.info("程序启动 (管理员: %s)", self._is_admin_now())

        # 工作线程
        self.worker = None
        self._workers = []

        # 顶部进度条的任务台账：token -> 百分比（None 表示未知）
        self._task_progress = {}
        self._paused_tasks = set()
        self._closing = False
        self._force_quit = False

        # 底部状态文案：显示 4 秒后恢复默认
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(self._reset_status)

        self._setup_ui()
        self._setup_window_grips()
        self._setup_styles()
        self._normalize_label_backgrounds()
        self._apply_animation_setting()
        self._restore_window_state()
        self._apply_layout_mode()
        self._setup_shortcuts()
        self._setup_tray()
        self._setup_appearance_listener()
        QTimer.singleShot(0, self._refresh_snapshot)

        # 恢复上次所在的页面；页面已被移除时回到首页
        last_page = str(self.settings.get("last_page", "home") or "home")
        if last_page not in PAGE_ORDER:
            last_page = "home"
        self._switch_page(last_page)


    # ---------------------------------------------------------------- 网络快照
    def _refresh_snapshot(self, force=False):
        """后台采集当前网络快照；上一条未结束时跳过，避免线程堆积。"""
        if self._closing:
            return
        worker = getattr(self, "_snapshot_worker", None)
        if worker is not None and worker.isRunning():
            return
        worker = NetSnapshotWorker(force=force)
        worker.done.connect(self._on_snapshot)
        self._snapshot_worker = worker
        self._start_worker(worker)

    def _on_snapshot(self, snapshot):
        self._snapshot_worker = None
        if snapshot is None:
            if self._closing:
                return
            # 快照失败也要结束「读取中…」并清掉刷新 pending，避免永久等待
            self._home_refresh_pending = False
            try:
                self._refresh_home_network_failed()
            except Exception:
                self.logger.exception("更新首页网络失败状态失败")
            return
        if self._closing:
            return
        self.state.set_snapshot(snapshot)
        try:
            title = getattr(self, "title_bar", None)
            if title is not None:
                title.conn_label.setText(snapshot.summary)
                title.conn_pill.setToolTip(
                    f"IP {snapshot.ipv4 or '--'} · 网关 {snapshot.gateway or '--'}"
                    f" · DNS {', '.join(snapshot.dns_servers) or '--'}")
                if getattr(title, "conn_dot", None) is not None:
                    title.conn_dot.set_style(
                        "ok" if snapshot.online else "error")
            if getattr(self, "side_live_label", None) is not None:
                self.side_live_label.setText(snapshot.summary)
            if getattr(self, "side_live_dot", None) is not None:
                self.side_live_dot.set_style(
                    "ok" if snapshot.online else "error")
            if getattr(self, "status_latency", None) is not None:
                self.status_latency.setText(
                    f"网关 {snapshot.gateway or '--'}")
            if getattr(self, "status_dns", None) is not None:
                dns = snapshot.dns_servers[0] if snapshot.dns_servers else "--"
                self.status_dns.setText(f"DNS {dns}")
            self._refresh_home_metrics()
            self._refresh_home_network()
            if getattr(self, "_home_refresh_pending", False):
                self._home_refresh_pending = False
                self._set_status("网络状态已更新", "ok")
                self._notify("网络状态已更新", "ok")
        except Exception:
            self.logger.exception("应用网络快照失败")

    # ---------------------------------------------------------------- 外观
    def _setup_appearance_listener(self):
        """「跟随系统」时监听系统深浅色变化；旧版 Qt 不连接也能正常工作。"""
        if str(self.settings.get("appearance", "dark")) != "system":
            return
        try:
            hints = QGuiApplication.styleHints()
            signal = getattr(hints, "colorSchemeChanged", None)
            if signal is not None and not getattr(
                    self, "_system_scheme_connected", False):
                signal.connect(self._on_system_scheme_changed)
                self._system_scheme_connected = True
        except Exception:
            self.logger.exception("监听系统外观失败")

    def _on_system_scheme_changed(self, *_args):
        if str(self.settings.get("appearance", "dark")) != "system":
            return
        self.apply_appearance("system")

    def apply_appearance(self, preference, persist=True):
        """切换外观：保存偏好 → 应用配色 → 重建界面。

        有耗时任务在跑时拒绝重建，避免把正在使用的页面控件删掉；
        返回是否成功切换。
        """
        running = [w for w in getattr(self, "_workers", [])
                   if w.isRunning() and not isinstance(w, _QUIET_WORKERS)]
        if running:
            self._set_status("请等待当前任务结束再切换外观", "warn", 5000)
            self._notify("请等待当前任务结束再切换外观", "warn")
            return False
        if persist:
            if not self.settings.update({"appearance": preference}):
                self._set_status(
                    f"外观设置保存失败：{self.settings.last_error}",
                    "error", 6000)
                return False
        self.appearance = theme.apply_scheme(preference)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._rebuild_ui()
        finally:
            QApplication.restoreOverrideCursor()
        self._setup_appearance_listener()
        self._set_status(
            "外观已切换为" + ("浅色" if self.appearance == "light" else "深色"),
            "ok")
        return True

    def _rebuild_ui(self):
        """按当前主题令牌重建整个中央部件，保留当前页面与窗口几何。"""
        current = self.current_page_key or "home"
        # 页面把计时器挂在窗口上；重建前先停掉，避免旧定时器写入新控件
        for name in ("_settings_timer", "_dl_timer", "_timer"):
            timer = getattr(self, name, None)
            if timer is not None:
                try:
                    timer.stop()
                    timer.deleteLater()
                except RuntimeError:
                    pass
        old = self.centralWidget()
        self.setCentralWidget(None)
        if old is not None:
            old.hide()
            old.deleteLater()
        self._setup_ui()
        self._setup_styles()
        self._normalize_label_backgrounds()
        self._apply_layout_mode()
        self._switch_page(current)

    # ---------------------------------------------------------------- 布局模式
    def _apply_layout_mode(self):
        """按窗口尺寸统一切换 compact / regular / wide。"""
        mode = mode_for(self.width(), self.height())
        if getattr(self, "layout_mode", None) == mode:
            return
        self.layout_mode = mode
        compact = mode == "compact"
        try:
            self.apply_shell_mode(mode)
            for head in self.findChildren(PageHead):
                head.set_compact(compact)
            for columns in self.findChildren(ResponsiveColumns):
                columns.set_compact(compact)
        except Exception:
            self.logger.exception("切换布局模式失败")

    # ---------------------------------------------------------------- 窗口状态
    def _restore_window_state(self):
        encoded = str(self.settings.get("window_geometry", "") or "")
        if encoded:
            try:
                self.restoreGeometry(QByteArray.fromBase64(encoded.encode("ascii")))
            except Exception:
                pass
        if str(self.settings.get("window_state", "")) == "maximized":
            self.showMaximized()
        self._clamp_to_screen()

    def _clamp_to_screen(self):
        """把窗口夹回可用工作区，避免恢复后出现在已拔掉的显示器上。"""
        if self.isMaximized() or self.isFullScreen():
            return
        try:
            from PySide6.QtGui import QGuiApplication
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is None:
                return
            available = screen.availableGeometry()
            geo = self.frameGeometry()
            width = min(max(geo.width(), 1024), available.width())
            height = min(max(geo.height(), 640), available.height())
            x = min(max(geo.x(), available.left()), available.right() - width + 1)
            y = min(max(geo.y(), available.top()), available.bottom() - height + 1)
            if (geo.width() != width or geo.height() != height
                    or geo.x() != x or geo.y() != y):
                self.setGeometry(x, y, width, height)
        except Exception:
            pass

    def _save_window_state(self):
        try:
            geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
            state = "maximized" if self.isMaximized() else "normal"
            self.settings.update({"window_geometry": geometry,
                                  "window_state": state})
        except Exception:
            pass

    def _start_worker(self, worker):
        """统一管理工作线程的启动：不阻塞界面，允许不同页面的任务并行。

        旧实现会在 GUI 线程上 wait(2000) 等待旧线程，切换页面执行新任务时
        界面会明显卡顿；现在只清理已结束的引用，任务之间不再互相等待。
        """
        self._workers = [w for w in self._workers if worker_running(w)]
        # finished 是 QThread 自带的线程结束信号，只用于清理任务台账；
        # 业务结果统一走 done / failed，避免被 Qt 的同名信号覆盖。
        worker.finished.connect(lambda *args, w=worker: self._on_worker_finished(w))
        worker.failed.connect(
            lambda msg, detail, w=worker: self._on_worker_failed(w, msg, detail))
        if hasattr(worker, "progress"):
            worker.progress.connect(
                lambda *args, w=worker: self._update_task(w, args[0] if args else 0))
        self._workers.append(worker)
        if not isinstance(worker, _QUIET_WORKERS):
            self.worker = worker
            self._begin_task(worker)
        worker.start()


    def _on_worker_failed(self, worker, message, detail):
        """后台任务异常：写日志与状态栏。

        具体页面的 done(None) 分支会给出更贴合场景的文案与 Toast，
        这里不再重复弹一条通用错误，避免同一次失败出现两套提示。
        """
        self.logger.error("后台任务失败 %s: %s | %s",
                          type(worker).__name__, message, detail)
        if not getattr(worker, "error_message", ""):
            worker.error_message = message
        if not self._closing:
            self._set_status(message, "error", 6000)


    def _apply_history_limit(self):
        """把设置中的历史上限同步到缓存模块。"""
        self.cache.max_records = self.settings.get_int(
            "history_limit", 20, 1, 100)

    def _apply_history_retention(self):
        """按“保留天数”清理过期历史；0 表示不按时间清理。"""
        days = self.settings.get_int("history_retention_days", 0, 0, 3650)
        if days <= 0:
            return
        try:
            removed = self.cache.prune_by_days(days)
        except Exception:
            self.logger.exception("清理过期历史失败")
            return
        if removed > 0:
            self.logger.info("已清理 %d 条超过 %d 天的历史记录", removed, days)

    def _on_history_save_failed(self, detail):
        """历史写入失败：在状态栏与 toast 明确提示，不假装保存成功。"""
        message = "历史保存失败，结果仍可在当前页面查看"
        if detail:
            message += f"（{detail}）"
        self._set_status(message, "error", 6000)
        self._notify(message, "error", 5000)


    def _on_worker_finished(self, worker):
        """工作线程完成后清理引用，并在窗口隐藏时发送桌面通知。"""
        if worker in self._workers:
            self._workers.remove(worker)
        if self.worker is worker:
            self.worker = None
        if not self._closing:
            # 延后一拍再释放：保证本轮事件里所有 done/failed 槽都执行完，
            # 页面槽不会在对象已删除后再读取 worker。
            QTimer.singleShot(0, lambda w=worker: self._release_worker(w))
        if not isinstance(worker, _QUIET_WORKERS):
            self._end_task(worker)
            if not self._closing:
                label = self._task_label(worker)
                if getattr(worker, "was_cancelled", False):
                    self._notify_desktop(f"{label}已取消", "任务已停止", "warn")
                elif getattr(worker, "error_message", ""):
                    self._notify_desktop(
                        f"{label}失败", worker.error_message, "error")
                else:
                    self._notify_desktop(
                        f"{label}完成", "可在对应页面查看结果", "ok")


    @staticmethod
    def _release_worker(worker):
        delete_later = getattr(worker, "deleteLater", None)
        if callable(delete_later):
            try:
                delete_later()
            except RuntimeError:
                pass

    # ---------------------------------------------------------------- 顶部进度条
    def _begin_task(self, token, percent=None):
        """登记后台任务；百分比未知时进度条先循环扫过。"""
        self._task_progress[token] = None if percent is None else float(percent)
        self._paused_tasks.discard(token)
        self._refresh_task_progress()


    def _update_task(self, token, percent):
        if token not in self._task_progress:
            return
        try:
            value = float(percent)
        except (TypeError, ValueError):
            return
        self._task_progress[token] = max(0.0, min(100.0, value))
        self._refresh_task_progress()


    def _pause_task(self, token):
        if token in self._task_progress:
            self._paused_tasks.add(token)
            self._refresh_task_progress()


    def _resume_task(self, token):
        if token in self._task_progress:
            self._paused_tasks.discard(token)
            self._refresh_task_progress()


    def _end_task(self, token):
        self._task_progress.pop(token, None)
        self._paused_tasks.discard(token)
        bar = getattr(self, "comet_bar", None)
        if bar is None or self._closing:
            return
        if not self._task_progress:
            bar.finish()
        else:
            self._refresh_task_progress()


    def _refresh_task_progress(self):
        """汇总并行任务：任一任务未知则循环扫过，否则取最大百分比。"""
        bar = getattr(self, "comet_bar", None)
        if bar is None or self._closing or not self._task_progress:
            return
        active = {k: v for k, v in self._task_progress.items()
                  if k not in self._paused_tasks}
        if not active:
            bar.pause()
            return
        if any(v is None for v in active.values()):
            if bar.state != "indeterminate":
                bar.start(None)
            return
        value = max(active.values())
        if bar.state in ("idle", "paused"):
            bar.start(value)
        else:
            bar.set_progress(value)


    def _setup_window_grips(self):
        """无边框窗口的四边/四角缩放热区（系统边框被去掉后由它们发起缩放）。"""
        specs = (
            ("left", (Qt.LeftEdge,), Qt.SizeHorCursor),
            ("right", (Qt.RightEdge,), Qt.SizeHorCursor),
            ("top", (Qt.TopEdge,), Qt.SizeVerCursor),
            ("bottom", (Qt.BottomEdge,), Qt.SizeVerCursor),
            ("top-left", (Qt.LeftEdge, Qt.TopEdge), Qt.SizeFDiagCursor),
            ("top-right", (Qt.RightEdge, Qt.TopEdge), Qt.SizeBDiagCursor),
            ("bottom-left", (Qt.LeftEdge, Qt.BottomEdge), Qt.SizeBDiagCursor),
            ("bottom-right", (Qt.RightEdge, Qt.BottomEdge), Qt.SizeFDiagCursor),
        )
        self._grips = [WindowGrip(self, anchor, edges, cursor, self)
                       for anchor, edges, cursor in specs]
        self._layout_window_grips()

    def _layout_window_grips(self):
        grips = getattr(self, "_grips", None)
        if not grips:
            return
        visible = not (self.isMaximized() or self.isFullScreen())
        for grip in grips:
            grip.place(self.width(), self.height())
            grip.setVisible(visible)
            if visible:
                grip.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_window_grips()
        self._apply_layout_mode()

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_layout_mode()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self._layout_window_grips()
        super().changeEvent(event)

    def _running_task_names(self):
        """当前仍在运行的后台任务（用于关闭确认）。"""
        active = []
        for worker in list(getattr(self, "_workers", [])):
            if isinstance(worker, _QUIET_WORKERS) or not worker.isRunning():
                continue
            active.append(_TASK_LABELS.get(type(worker).__name__, "后台任务"))
        dl_worker = getattr(self, "_dl_worker", None)
        if (dl_worker is not None and dl_worker.isRunning()
                and dl_worker not in self._workers):
            active.append("文件下载")
        return sorted(set(active))

    def _task_label(self, worker):
        return _TASK_LABELS.get(type(worker).__name__, "后台任务")

    # ---------------------------------------------------------------- 托盘 / 通知
    def _setup_tray(self):
        """按设置创建系统托盘；不可用时静默降级。"""
        if getattr(self, "_tray", None) is not None:
            return
        if not self.settings.get_bool("tray_enabled", True):
            return
        try:
            from ui.tray import AppTray
            self._tray = AppTray(self, icon=self.windowIcon())
        except Exception:
            self.logger.exception("创建系统托盘失败")
            self._tray = None

    def _apply_tray_settings(self):
        """设置页切换托盘开关后立即生效。"""
        if self.settings.get_bool("tray_enabled", True):
            self._setup_tray()
        else:
            tray = getattr(self, "_tray", None)
            if tray is not None:
                tray.hide()
            self._tray = None

    def _notify_desktop(self, title, message, tone="info", force=False):
        """窗口不可见时用系统托盘气泡提示任务结果。"""
        if not force and self.isVisible() and not self.isMinimized():
            return
        tray = getattr(self, "_tray", None)
        if tray is not None:
            tray.notify(title, message, tone)

    def _on_online_changed(self, online):
        """断网/恢复提醒（用户可关闭）；首次快照只记录状态不提醒。"""
        if not hasattr(self, "_online_seen"):
            self._online_seen = bool(online)
            return
        if self._online_seen == bool(online):
            return
        self._online_seen = bool(online)
        if not self.settings.get_bool("notify_network_change", True):
            return
        if online:
            self._set_status("网络已恢复", "ok")
            self._notify_desktop("网络已恢复", "已重新连接互联网", "ok")
        else:
            self._set_status("网络已断开", "error", 6000)
            self._notify_desktop("网络已断开", "当前无法访问互联网", "error")

    @staticmethod
    def _is_offscreen():
        from PySide6.QtWidgets import QApplication
        try:
            return QApplication.platformName().lower() == "offscreen"
        except Exception:
            return False

    def _confirm_close_with_tasks(self, tasks):
        """有关键任务运行时确认退出；离屏测试中不弹模态框。"""
        if not tasks or self._is_offscreen():
            return True
        detail = "、".join(tasks)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("任务进行中")
        box.setText(f"仍有任务在进行：{detail}")
        extra = "退出会取消这些任务。"
        if "文件下载" in tasks:
            extra += "\n已下载的分片会保留，下次用同一链接可继续。"
        box.setInformativeText(extra)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        return box.exec() == QMessageBox.Yes

    def closeEvent(self, event):
        """窗口关闭时确保所有线程安全退出"""
        if self._closing:
            if self._shutdown_pending():
                event.ignore()
            else:
                timer = getattr(self, "_shutdown_timer", None)
                if timer is not None:
                    timer.stop()
                tray = getattr(self, "_tray", None)
                if tray is not None:
                    tray.hide()
                event.accept()
                if self._force_quit:
                    QTimer.singleShot(0, QApplication.instance().quit)
            return
        # 设置页可能还有未落盘的防抖保存，先立即写入再退出
        settings_timer = getattr(self, "_settings_timer", None)
        if settings_timer is not None and settings_timer.isActive():
            settings_timer.stop()
            saver = getattr(self, "_save_settings", None)
            if callable(saver):
                saver()

        # 关闭到托盘：隐藏窗口，下载/诊断继续在后台运行
        if not self._force_quit and self._should_hide_to_tray():
            self._save_window_state()
            self.hide()
            event.ignore()
            tray = getattr(self, "_tray", None)
            if tray is not None:
                tray.notify("仍在后台运行", "网络优化助手已最小化到托盘")
            return

        tasks = self._running_task_names()
        if not self._force_quit and not self._confirm_close_with_tasks(tasks):
            event.ignore()
            return

        self._save_window_state()
        timer = getattr(self, "_snapshot_timer", None)
        if timer is not None:
            timer.stop()
        # 停止流量采样线程，避免退出时仍在使用已销毁的监控对象
        sampler = getattr(self, "net_sampler", None)
        if sampler is not None:
            sampler.stop()

        # 停止顶部进度条动画，避免退出时定时器仍在运行
        self._closing = True
        if getattr(self, "comet_bar", None) is not None:
            self.comet_bar.stop()
        self._task_progress.clear()
        self._paused_tasks.clear()

        # 停止下载进度定时器并取消下载，避免退出时线程残留占用文件
        dl_timer = getattr(self, "_dl_timer", None)
        if dl_timer is not None:
            dl_timer.stop()
        if getattr(self, "_dl", None) is not None:
            self._dl.cancel()
        dl_worker = getattr(self, "_dl_worker", None)
        if dl_worker is not None and dl_worker not in self._workers:
            self._workers.append(dl_worker)

        # 通知支持取消的任务（测速/DNS）尽快退出
        for w in list(self._workers):
            cancel = getattr(w, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:
                    pass

        if self._shutdown_pending():
            self._set_status("正在退出，等待后台任务保存并结束…", "info", 0)
            self.setEnabled(False)
            self._shutdown_timer = QTimer(self)
            self._shutdown_timer.setInterval(50)
            self._shutdown_timer.timeout.connect(self._poll_shutdown)
            self._shutdown_timer.start()
            event.ignore()
            return
        tray = getattr(self, "_tray", None)
        if tray is not None:
            tray.hide()
        event.accept()
        if self._force_quit:
            QTimer.singleShot(0, QApplication.instance().quit)

    def _shutdown_pending(self):
        workers = list(self._workers)
        workers.append(getattr(self, "net_sampler", None))
        return any(worker_running(worker) for worker in workers)

    def _poll_shutdown(self):
        if not self._shutdown_pending():
            self._shutdown_timer.stop()
            self.close()


    def _switch_page(self, page_key):
        """切换页面"""
        page_map = {
            "home": (self.home_page, "总览", "欢迎使用网络优化助手"),
            "diagnose": (self.diagnose_page, "网络诊断", "自动检测网络问题，找出故障原因"),
            "repair": (self.repair_page, "一键修复", "自动修复常见网络问题"),
            "speed": (self.speed_page, "网速测试", "测试您的网络速度和延迟"),
            "dns": (self.dns_page, "DNS 优化", "测试并推荐最优DNS服务器"),
            "devices": (self.devices_page, "设备管理", "查看并管理局域网已连接设备"),
            "wifi": (self.wifi_page, "Wi-Fi 检测", "检测Wi-Fi信号质量，获取优化建议"),
            "downloader": (self.downloader_page, "下载加速", "分段并发加速下载网页与文件"),
            "history": (self.history_page, "历史记录", "查看之前的诊断、修复和测速记录"),
            "settings": (self.settings_page, "设置", "调整测速、历史与探测方式"),
        }

        if page_key in page_map:
            page, title, subtitle = page_map[page_key]
            view = getattr(self, "page_views", {}).get(page_key, page)
            self.pages.setCurrentWidget(view)
            self.title_label.setText(title)
            self.subtitle_label.setText(subtitle)

            self.logger.info("切换到页面: %s", title)

            # 当前DNS在首次进入 DNS 页时才检测，避免启动时执行 ipconfig
            if page_key == "dns" and not getattr(self, "_dns_loaded", False):
                self._load_current_dns()

            # 更新导航按钮状态
            for key, btn in self.nav_buttons.items():
                if hasattr(btn, "set_active"):
                    btn.set_active(key == page_key)
                else:
                    btn.setStyleSheet(theme.nav_button(active=(key == page_key)))
            self.set_screen(page_key)
            # 中部滚动区里，确保选中项在可视范围内
            active_btn = self.nav_buttons.get(page_key)
            if active_btn is not None and self.nav_scroll.widget().isAncestorOf(active_btn):
                self.nav_scroll.ensureWidgetVisible(active_btn, 0, 8)

            self.current_page_key = page_key

            # 记住上次页面（只在变化时写盘，避免频繁切页造成写放大）
            if str(self.settings.get("last_page", "")) != page_key:
                self.settings.update({"last_page": page_key})

            # 切页时刷新依赖历史/快照的页面，避免展示启动时的旧数据
            try:
                if page_key == "history":
                    self._load_history()
                elif page_key == "home":
                    refresh_head = getattr(self, "_refresh_home_head", None)
                    if callable(refresh_head):
                        refresh_head()
                    self._refresh_home_score()
                    self._refresh_home_metrics()
                    self._refresh_home_network()
                elif page_key == "downloader":
                    sync = getattr(self, "_sync_downloader_settings", None)
                    if callable(sync):
                        sync()
                elif page_key in ("wifi", "settings"):
                    snapshot = self.state.snapshot
                    if snapshot is None:
                        self._refresh_snapshot()
                    if page_key == "settings":
                        refresh = getattr(
                            self, "_refresh_settings_summary", None)
                        if callable(refresh):
                            refresh()
                        reload_form = getattr(
                            self, "_load_settings_into_form", None)
                        if callable(reload_form):
                            reload_form()
            except Exception:
                self.logger.exception("刷新页面数据失败: %s", page_key)


    def _set_status(self, text, tone="info", duration_ms=4000):
        """在底部状态条显示一条操作反馈，超时后恢复默认文案。

        ``tone`` 支持 info / ok / warn / error；长文本完整内容放在 tooltip。
        这是全局 79 处反馈的唯一出口，保证错误不会再写进隐藏控件。
        """
        label = getattr(self, "status_bar", None)
        if label is None:
            return
        text = str(text or "")
        colors = {
            "info": theme.TEXT_3,
            "ok": theme.SUCCESS,
            "warn": theme.WARNING,
            "error": theme.ERROR,
        }
        label.setText(text)
        label.setToolTip(text)
        label.setStyleSheet(
            f"color: {colors.get(tone, theme.TEXT_3)};"
            " background: transparent;"
            f" font-size: {theme.text_size(9)}px;")
        timer = getattr(self, "_status_timer", None)
        if timer is None:
            return
        timer.stop()
        if duration_ms and duration_ms > 0:
            timer.start(int(duration_ms))

    def _reset_status(self):
        """状态条恢复默认文案。"""
        label = getattr(self, "status_bar", None)
        if label is None:
            return
        label.setText("网络就绪")
        label.setToolTip("")
        label.setStyleSheet(
            f"color: {theme.TEXT_3}; background: transparent;"
            f" font-size: {theme.text_size(9)}px;")

    # ---------------------------------------------------------------- 快捷键
    def _setup_shortcuts(self):
        """全局快捷键：Ctrl+1..0 切页、Ctrl+, 设置、F5 刷新、Esc 收起提示。"""
        self._shortcuts = []
        for index, key in enumerate(PAGE_ORDER):
            sequence = "Ctrl+0" if index == 9 else f"Ctrl+{index + 1}"
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(lambda k=key: self._switch_page(k))
            self._shortcuts.append(shortcut)

        settings_shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        settings_shortcut.activated.connect(
            lambda: self._switch_page("settings"))
        self._shortcuts.append(settings_shortcut)

        refresh_shortcut = QShortcut(QKeySequence("F5"), self)
        refresh_shortcut.activated.connect(self._refresh_current_page)
        self._shortcuts.append(refresh_shortcut)

        escape_shortcut = QShortcut(QKeySequence("Escape"), self)
        escape_shortcut.activated.connect(self._dismiss_overlays)
        self._shortcuts.append(escape_shortcut)

        # 导航项 tooltip 标注对应快捷键
        for index, key in enumerate(PAGE_ORDER):
            item = getattr(self, "nav_buttons", {}).get(key)
            if item is None:
                continue
            sequence = "Ctrl+0" if index == 9 else f"Ctrl+{index + 1}"
            item.setToolTip(f"{getattr(item, '_text', '')}（{sequence}）")

    def _refresh_current_page(self):
        """F5：刷新当前页可安全重取的数据。"""
        key = getattr(self, "current_page_key", "home")
        if key == "home":
            self._home_refresh()
        elif key == "history":
            self._load_history()
            self._set_status("历史记录已刷新", "ok")
        elif key == "devices":
            self._start_devices_scan()
        elif key == "wifi":
            self._start_wifi_check()
        elif key == "dns":
            self._load_current_dns()
        else:
            self._set_status("当前页面无需刷新")

    def _should_hide_to_tray(self):
        """关闭窗口时是否隐藏到托盘而不是退出。"""
        tray = getattr(self, "_tray", None)
        return bool(
            tray is not None and getattr(tray, "available", False)
            and self.settings.get_bool("close_to_tray", False))

    def _dismiss_overlays(self):
        """Esc：收起 toast，把焦点交还内容区。"""
        toast = getattr(getattr(self, "content_widget", None), "_app_toast", None)
        if toast is not None:
            toast.hide()
        content = getattr(self, "content_widget", None)
        if content is not None:
            content.setFocus()

    def _notify(self, text, tone="info", duration_ms=2800):
        """在内容区底部显示一条轻量反馈。"""
        try:
            from ui.toast import notify
            return notify(self.content_widget, text, tone, duration_ms)
        except Exception:
            return None


    def _is_admin_now(self):
        """检测当前是否以管理员身份运行"""
        try:
            if not IS_WINDOWS:
                return True
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False


    def _request_admin_relaunch(self):
        """请求以管理员身份重新启动程序"""
        reply = QMessageBox.question(
            self, "以管理员身份运行",
            "即将关闭当前程序，并以【管理员身份】重新启动。\n"
            "重新启动后会自动弹出系统权限确认窗口，请点击「是」。\n\n"
            "是否继续？",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        self.logger.info("用户请求以管理员身份重新启动")
        started = relaunch_as_admin()
        if started:
            self.close()
        else:
            QMessageBox.warning(
                self, "启动失败",
                "无法以管理员身份启动。\n请手动关闭软件后，右键图标选择「以管理员身份运行」。")
