"""多线程下载器页面：分片泳道、镜像源与加速设置，对应设计稿 screen-08。"""

import os
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QSizePolicy, QWidget,
)

import core.theme as theme
from core.downloader import validate_url
from core.engines import create_chart, create_downloader as Downloader
from core.paths import get_data_dir
from ui import icons
from ui.kit import (
    Bar, Card, LaneChart, Pill, ProgressRing, Switch, ghost_button,
    hbox, hline, ic, lbl, mono, page_head, primary_button, vbox,
)
from ui.responsive import ResponsiveColumns
from ui.workers import DownloadWorker

_EMPTY = "未开始下载"


class _MetaElideWatcher(QObject):
    """窗口/布局变化后按新的可用宽度重新省略 dl_meta。"""

    def __init__(self, page):
        super().__init__(page)
        self._page = page

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            try:
                self._page._refresh_dl_meta_elide()
            except RuntimeError:
                pass
        return False


class DownloaderPageMixin:
    """下载器页：多源加速、进度/速率与暂停续传。"""

    def _create_downloader_page(self):
        """创建多线程下载器页面"""
        self.downloader_page = QWidget()
        self._dl = None          # 当前 Downloader
        self._dl_worker = None   # DownloadWorker
        self._dl_timer = None    # 进度刷新定时器
        self._prev_done = 0.0
        self._prev_t = 0.0
        self._activity_at = 0.0   # 最近一次有实际下载进展的时间点（用于卡住提示）
        self._dl_ema = None       # 实时速率 EMA 平滑值（借鉴 PCL-CE 基于真实字节数平滑测速）

        layout = vbox(14, (0, 0, 0, 0), self.downloader_page)

        conns = self._dl_conns()
        self.dl_open_btn = ghost_button("打开文件夹")
        self.dl_open_btn.clicked.connect(self._open_download_dir)
        new_task = primary_button("新建任务")
        new_task.clicked.connect(self._dl_new_task)
        self.dl_head = page_head(
            "DOWNLOAD / SEGMENTED",
            "多线程，把带宽用满。",
            "镜像自动探测，支持断点续传；下载过程与结果都来自真实任务。",
            [self.dl_open_btn, new_task])
        layout.addWidget(self.dl_head)

        # ---- 地址栏：URL + 保存目录 + 开始下载 ----
        bar = QFrame()
        bar.setStyleSheet(
            f"QFrame#dlBar {{ border: 1px solid {theme.LINE}; border-radius: 10px;"
            f" background-color: {theme.INSET}; }}")
        bar.setObjectName("dlBar")
        bar.setFixedHeight(42)
        bar_layout = hbox(8, (13, 6, 6, 6), bar)
        bar_layout.addWidget(ic("globe", 13, theme.TEXT_3))

        self.dl_url_edit = QLineEdit()
        self.dl_url_edit.setPlaceholderText(
            "粘贴 http/https 下载链接，如 https://example.com/file.zip")
        self.dl_url_edit.setToolTip("粘贴 http/https 下载链接，按 Enter 或点击开始下载")
        self.dl_url_edit.returnPressed.connect(self._start_download)
        self.dl_url_edit.setStyleSheet(
            "QLineEdit { background: transparent; border: none;"
            f" font-family: Consolas; font-size: {theme.text_size(10)}px;"
            f" color: {theme.TEXT_2}; padding: 0; }}"
            f"QLineEdit:focus {{ color: {theme.TEXT_MAIN}; }}")
        bar_layout.addWidget(self.dl_url_edit, 1)

        folder = QFrame()
        folder.setStyleSheet(
            f"QFrame#dlFolder {{ border-left: 1px solid {theme.LINE};"
            f" border-right: 1px solid {theme.LINE}; background: transparent; }}")
        folder.setObjectName("dlFolder")
        folder_layout = hbox(6, (10, 0, 10, 0), folder)
        folder_layout.addWidget(ic("folder", 11, theme.TEXT_4))
        self.dl_dir_edit = QLineEdit()
        self.dl_dir_edit.setReadOnly(True)
        self.dl_dir_edit.setFixedWidth(86)
        self.dl_dir_edit.setCursor(Qt.PointingHandCursor)
        self.dl_dir_edit.setToolTip("点击更换保存文件夹")
        self.dl_dir_edit.setStyleSheet(
            "QLineEdit { background: transparent; border: none;"
            f" font-family: Consolas; font-size: {theme.text_size(9)}px;"
            f" color: {theme.TEXT_3}; padding: 0; }}")
        self.dl_dir_edit.mousePressEvent = (
            lambda event: self._choose_download_dir())
        folder_layout.addWidget(self.dl_dir_edit)
        bar_layout.addWidget(folder)

        self.dl_start_btn = primary_button("开始下载")
        self.dl_start_btn.clicked.connect(self._start_download)
        bar_layout.addWidget(self.dl_start_btn)

        self.dl_settings_btn = QPushButton("⚙")
        self.dl_settings_btn.setFixedSize(32, 32)
        self.dl_settings_btn.setCursor(Qt.PointingHandCursor)
        self.dl_settings_btn.setToolTip("下载设置：进入设置页调整最大并发连接数")
        self.dl_settings_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {theme.TEXT_2};"
            f" border: 1px solid {theme.LINE}; border-radius: 7px;"
            ' font-family: "Segoe UI Symbol"; font-size: 13px; padding: 0; }'
            f"QPushButton:hover {{ border-color: {theme.LINE_STRONG};"
            f" color: {theme.TEXT_MAIN}; }}")
        self.dl_settings_btn.clicked.connect(lambda: self._switch_page("settings"))
        bar_layout.addWidget(self.dl_settings_btn)
        layout.addWidget(bar, 0)

        body = ResponsiveColumns(left_stretch=16, right_stretch=10)
        layout.addWidget(body, 1)

        # ================= 左列：下载进度 + 队列 =================
        left = body.left

        progress_card = Card(16, 0)
        head = hbox(12, (0, 0, 0, 14))
        self.dl_status = lbl("未开始下载", 11, theme.TEXT_MAIN, 600)
        self.dl_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.dl_status, 1)
        self.dl_engine_pill = Pill("引擎：内置", "dim", None, small=True)
        head.addWidget(self.dl_engine_pill)
        self.dl_speed_pill = Pill("-- MB/s", "dim", None, small=True)
        head.addWidget(self.dl_speed_pill)
        progress_card.body.addLayout(head)

        info_row = hbox(18, (0, 0, 0, 0))
        info_row.setAlignment(Qt.AlignVCenter)
        self.dl_ring = ProgressRing(104, 0)
        info_row.addWidget(self.dl_ring, 0, Qt.AlignVCenter)

        info = vbox(0, (0, 0, 0, 0))
        self.dl_file_label = lbl(_EMPTY, 12, theme.TEXT_MAIN, 600)
        self.dl_file_label.setMinimumWidth(0)
        self.dl_file_label.setSizePolicy(
            QSizePolicy.Ignored, QSizePolicy.Preferred)
        info.addWidget(self.dl_file_label)

        self.dl_meta = mono(
            f"-- / -- · 剩余 --:-- · {conns} 线程", 9, theme.TEXT_3)
        self.dl_meta.setContentsMargins(0, 6, 0, 0)
        self.dl_meta.setMinimumWidth(0)
        self.dl_meta.setSizePolicy(
            QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._dl_meta_full = ""
        info.addWidget(self.dl_meta)
        self._dl_meta_watcher = _MetaElideWatcher(self)
        self.dl_meta.installEventFilter(self._dl_meta_watcher)
        self._dl_meta_width = 0

        self.dl_bar = Bar(0.0, theme.PAPER, 5)
        self.dl_bar.setContentsMargins(0, 12, 0, 0)
        info.addWidget(self.dl_bar)

        transfer = hbox(8, (0, 8, 0, 0))
        self.dl_done_label = mono("已下载 --", 8, theme.TEXT_4)
        self.dl_speed_label = mono("-- MB/s", 8, theme.MINT)
        transfer.addWidget(self.dl_done_label)
        transfer.addStretch()
        transfer.addWidget(self.dl_speed_label)
        info.addLayout(transfer)
        info_row.addLayout(info, 1)
        progress_card.body.addLayout(info_row)

        # 固定高度的操作栏：按钮显示/隐藏不会推挤进度信息或撑宽卡片
        actions_host = QWidget()
        actions_host.setFixedHeight(theme.HIT_SMALL)
        self._dl_actions_host = actions_host
        actions = hbox(8, (0, 12, 0, 0), actions_host)
        self.dl_open_file_btn = ghost_button(
            "打开文件", icon_name="folder")
        self.dl_open_file_btn.clicked.connect(self._open_downloaded_file)
        self.dl_pause_btn = ghost_button("暂停", icon_name="pause")
        self.dl_pause_btn.clicked.connect(self._toggle_pause)
        self.dl_cancel_btn = ghost_button(
            "取消", icon_name="x", danger=True)
        self.dl_cancel_btn.clicked.connect(self._cancel_download)
        self.dl_delete_btn = ghost_button(
            "删除任务", icon_name="x", danger=True)
        self.dl_delete_btn.clicked.connect(self._delete_download_task)
        actions.addWidget(self.dl_open_file_btn)
        actions.addWidget(self.dl_delete_btn)
        actions.addStretch()
        actions.addWidget(self.dl_pause_btn)
        actions.addWidget(self.dl_cancel_btn)
        for button in (self.dl_open_file_btn, self.dl_delete_btn,
                       self.dl_pause_btn, self.dl_cancel_btn):
            button.hide()
        progress_card.body.addWidget(actions_host)

        progress_card.body.addSpacing(15)
        progress_card.body.addWidget(hline())
        progress_card.body.addSpacing(15)

        chunk_head = hbox(12, (0, 0, 0, 9))
        chunk_head.addWidget(lbl("分片进度", 9, theme.TEXT_3, 400, True, 1.0))
        chunk_head.addStretch()
        self.dl_lanes_note = lbl(f"{conns} 线程 · 自动分片", 9,
                                 theme.TEXT_3, 400, True, 0.8)
        chunk_head.addWidget(self.dl_lanes_note)
        progress_card.body.addLayout(chunk_head)

        self.dl_lanes = LaneChart(8, 40, 0)
        progress_card.body.addWidget(self.dl_lanes)

        legend = hbox(6, (0, 11, 0, 0))
        legend.addWidget(self._dl_legend("已完成分片", theme.MINT))
        legend.addStretch()
        legend.addWidget(self._dl_legend("正在写入", theme.PAPER_TONE))
        legend.addStretch()
        legend.addWidget(lbl("未分配", 8, theme.TEXT_4, 400, True))
        progress_card.body.addLayout(legend)

        # 保留原有 QProgressBar 属性（离屏 / 自动化兼容），界面用上面的 Bar 呈现
        self.dl_progress = QProgressBar()
        self.dl_progress.setRange(0, 1000)
        self.dl_progress.setValue(0)
        self.dl_progress.hide()
        progress_card.body.addWidget(self.dl_progress)
        left.addWidget(progress_card, 1)

        queue_card = Card(16, 0)
        queue_card.head("下载队列", "单任务")
        queue_card.body.addSpacing(10)
        self.dl_queue_hint = lbl(
            "当前版本一次处理一个下载任务。\n粘贴新链接并点击「开始下载」即可替换当前任务；"
            "完成后可在保存目录中查看文件。",
            10, theme.TEXT_3, 400, False, 0, wrap=True)
        queue_card.body.addWidget(self.dl_queue_hint)
        left.addWidget(queue_card)

        # ================= 右列：镜像源 + 实时速度 + 设置 =================
        right = body.right

        mirrors = Card(16, 0)
        mirrors.head("镜像源", "AUTO")
        mirrors.body.addSpacing(12)
        self.dl_mirror_note = lbl(
            "未开始下载。启用加速后，程序会在下载时探测镜像并选择较快的源。",
            10, theme.TEXT_3, 400, False, 0, wrap=True)
        mirrors.body.addWidget(self.dl_mirror_note)
        mirrors.body.addSpacing(10)
        hint_row = hbox(8, (10, 8, 10, 8))
        hint_row.addWidget(ic("check", 12, theme.MINT))
        self.dl_mirror_status = lbl("等待下载任务", 10, theme.TEXT_2)
        hint_row.addWidget(self.dl_mirror_status)
        hint_row.addStretch()
        hint = QFrame()
        hint.setObjectName("dlMirrorHint")
        hint.setLayout(hint_row)
        hint.setStyleSheet(
            f"QFrame#dlMirrorHint {{ border: 1px solid {theme.LINE};"
            " border-radius: 8px; background: transparent; }")
        mirrors.body.addWidget(hint)
        right.addWidget(mirrors)

        speed = Card(16, 0)
        speed_head = hbox(12, (0, 0, 0, 14))
        speed_head.addWidget(lbl("实时速度", 11, theme.TEXT_MAIN, 600))
        speed_head.addStretch()
        speed_head.addWidget(lbl("30 S", 9, theme.TEXT_3, 400, True, 0.8))
        speed.body.addLayout(speed_head)
        self.dl_chart = create_chart([])
        speed.body.addWidget(self.dl_chart, 1)
        chart_foot = hbox(8, (0, 6, 0, 0))
        self.dl_chart_speed = mono("-- MB/s", 9, theme.TEXT_3)
        chart_foot.addWidget(self.dl_chart_speed)
        chart_foot.addStretch()
        self.dl_peak_label = mono("峰值 --", 9, theme.TEXT_3)
        chart_foot.addWidget(self.dl_peak_label)
        speed.body.addLayout(chart_foot)
        right.addWidget(speed, 1)

        settings = Card(16, 0, tone=theme.INK)
        settings.head("加速设置", "SAVED")
        settings.body.addSpacing(14)
        settings.body.addWidget(self._dl_setting_row(
            "并发线程", self._dl_conn_select(conns), top_border=False))
        self.dl_mirror_switch = Switch(
            self.settings.get_bool("download_mirror", True))
        self.dl_mirror_switch.setToolTip(
            "大文件会并发探测第三方镜像并按实测速度选择来源；\n"
            "关闭后只从原始地址下载，不再向镜像站点发送链接。")
        self.dl_mirror_switch.toggled.connect(self._dl_mirror_toggled)
        settings.body.addWidget(self._dl_setting_row(
            "镜像加速", self.dl_mirror_switch, top_border=True))
        settings.body.addWidget(self._dl_setting_row(
            "分片方式", mono("自动", 10, theme.TEXT_MAIN), top_border=True))
        settings.body.addWidget(self._dl_setting_row(
            "断点续传", Pill("始终启用", "ok", "ok", small=True),
            top_border=True))
        right.addWidget(settings)

        self._dl_speed_hist = []
        self._dl_peak = 0.0
        self._dl_cancelling = False
        self._dl_meta_full = ""

        self.dl_dir_edit.setText(self._default_dir())
        self._dl_sync_dir_label()

    # ---------------------------------------------------------------- 组件
    @staticmethod
    def _dl_legend(text, color):
        row = QWidget()
        layout = hbox(6, (0, 0, 0, 0), row)
        swatch = QLabel()
        swatch.setFixedSize(7, 7)
        swatch.setStyleSheet(theme.translate_qss(
            f"background-color: {color}; border-radius: 1px;", theme.PAPER_TONE))
        layout.addWidget(swatch)
        layout.addWidget(lbl(text, 8, theme.TEXT_4, 400, True))
        return row

    @staticmethod
    def _dl_mirror_row(name, value, ratio, value_color=theme.MINT,
                       top_border=False, top_pad=8, bottom_pad=8):
        row = QWidget()
        layout = vbox(0, (0, 0, 0, 0), row)
        if top_border:
            layout.addWidget(hline())
        inner = vbox(0, (0, top_pad, 0, bottom_pad))
        top = hbox(10, (0, 0, 0, 0))
        top.addWidget(lbl(name, 9, theme.TEXT_MAIN))
        top.addStretch()
        top.addWidget(lbl(value, 9, value_color, 400, True))
        inner.addLayout(top)
        bar = Bar(ratio, theme.PAPER, 4)
        bar.setContentsMargins(0, 6, 0, 0)
        inner.addWidget(bar)
        layout.addLayout(inner)
        return row

    @staticmethod
    def _dl_setting_row(key, control, top_border=False):
        row = QWidget()
        layout = vbox(0, (0, 0, 0, 0), row)
        if top_border:
            layout.addWidget(hline())
        inner = hbox(10, (0, 7, 0, 7))
        inner.addWidget(lbl(key, 9, theme.TEXT_3))
        inner.addStretch()
        inner.addWidget(control)
        layout.addLayout(inner)
        return row

    def _dl_conn_select(self, current):
        select = QComboBox()
        select.setFixedSize(46, 22)
        select.setCursor(Qt.PointingHandCursor)
        select.setToolTip("调整并发线程数")
        select.addItems(["1", "4", "8", "12", "16"])
        value = str(current)
        if select.findText(value) < 0:
            select.addItem(value)
        select.setCurrentText(value)
        select.setStyleSheet(
            "QComboBox { background: transparent; border: none; padding: 0;"
            f" font-family: Consolas; font-size: {theme.text_size(9)}px;"
            f" color: {theme.TEXT_MAIN}; }}"
            "QComboBox::drop-down { width: 0px; border: none; }"
            "QComboBox QAbstractItemView {"
            f" background-color: {theme.BG_CARD}; color: {theme.TEXT_MAIN};"
            f" border: 1px solid {theme.LINE};"
            f" selection-background-color: {theme.SELECTION};"
            f" font-family: Consolas; font-size: {theme.text_size(9)}px; }}")
        select.currentTextChanged.connect(self._dl_conn_changed)
        self.dl_conn_select = select
        return select

    def _dl_conn_changed(self, text):
        try:
            value = max(1, min(16, int(text)))
        except (TypeError, ValueError):
            return
        self.settings.update({"download_connections": value})
        self._set_status(f"并发线程数已设为 {value}", "ok")

    def _dl_mirror_toggled(self, checked):
        self.settings.update({"download_mirror": bool(checked)})
        self._set_status(
            "镜像加速已开启" if checked else "镜像加速已关闭，仅使用原始地址",
            "ok")

    def _sync_downloader_settings(self):
        """从设置页返回时同步线程数与镜像开关，避免两处显示不一致。"""
        conns = self._dl_conns()
        select = getattr(self, "dl_conn_select", None)
        if select is not None:
            target = str(conns)
            if select.findText(target) < 0:
                select.addItem(target)
            if select.currentText() != target:
                select.setCurrentText(target)
        switch = getattr(self, "dl_mirror_switch", None)
        if switch is not None:
            desired = self.settings.get_bool("download_mirror", True)
            if switch.isChecked() != desired:
                switch.setChecked(desired)

    def _dl_conns(self):
        try:
            conns = int(self.settings.get("download_connections", 8))
        except (TypeError, ValueError):
            conns = 8
        return max(1, min(16, conns))

    def _dl_sync_dir_label(self):
        path = self.dl_dir_edit.text().strip() or self._default_dir()
        name = os.path.basename(path.rstrip("\\/")) or path
        self.dl_dir_edit.setText(name)
        self.dl_dir_edit.setToolTip(f"保存到：{path}（点击更换文件夹）")

    def _dl_new_task(self):
        """清空地址并聚焦输入，准备新任务。"""
        if self._dl_worker is not None and self._dl_worker.isRunning():
            self._set_status("当前已有下载任务进行中", "warn")
            return
        self.dl_url_edit.clear()
        self.dl_url_edit.setFocus()
        self._reset_dl_view("新建任务")
        try:
            self.dl_mirror_note.setText(
                "未开始下载。启用镜像加速后，程序会在下载时探测镜像并选择较快的源。"
                if self.settings.get_bool("download_mirror", True)
                else "未开始下载。镜像加速已关闭，将只使用原始地址。")
        except Exception:
            pass
        self._set_dl_controls(False)

    # ---------------------------------------------------------------- 目录
    def _choose_download_dir(self):
        default = self.settings.get("download_dir", "") or get_data_dir()
        d = QFileDialog.getExistingDirectory(self, "选择保存文件夹", default)
        if d:
            self._prev_done = 0.0
            self.settings.update({"download_dir": d})
            self.dl_dir_edit.setText(d)
            self._dl_sync_dir_label()

    def _default_dir(self):
        configured = (self.settings.get("download_dir", "") or "").strip()
        if configured:
            return configured
        return os.path.join(get_data_dir(), "downloads")

    def _open_download_dir(self):
        """用资源管理器打开当前文件所在目录（没开始下载时打开默认保存目录）"""
        target = None
        d = self._dl
        if d is not None and getattr(d, "filepath", ""):
            parent = os.path.dirname(d.filepath)
            if os.path.isdir(parent):
                target = parent
        if not target:
            configured = (self.settings.get("download_dir", "") or "").strip()
            target = configured or self._default_dir()
        try:
            os.makedirs(target, exist_ok=True)
            if os.name == "nt":
                os.startfile(target)   # type: ignore[attr-defined]
            else:
                self._set_status("仅支持 Windows 打开文件夹")
        except Exception as e:
            self._set_status(f"无法打开文件夹：{e}")

    # ---------------------------------------------------------------- 格式化
    @staticmethod
    def _elide_filename(name, limit=46):
        name = str(name or "")
        return name if len(name) <= limit else name[: limit - 1] + "…"

    def _fmt_size(self, n):
        try:
            n = max(0, int(n))
        except Exception:
            return "--"
        if n >= 1024 ** 3:
            return f"{n / 1024 ** 3:.1f} GB"
        if n >= 1024 ** 2:
            return f"{n / 1024 ** 2:.1f} MB"
        if n >= 1024:
            return f"{n / 1024:.1f} KB"
        return f"{n} B"

    def _fmt_dl_speed(self, bps):
        try:
            bps = max(0, int(bps))
        except Exception:
            return "--"
        return self._fmt_size(bps) + "/s"

    @staticmethod
    def _fmt_eta(seconds):
        try:
            seconds = max(0, int(seconds))
        except (TypeError, ValueError):
            return "--:--"
        if seconds > 7 * 86400:
            return "--:--"
        if seconds >= 3600:
            return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    # ---------------------------------------------------------------- 状态
    def _set_dl_controls(self, running):
        self.dl_start_btn.setEnabled(not running)
        self.dl_url_edit.setEnabled(not running)
        self.dl_dir_edit.setEnabled(not running)
        self.dl_pause_btn.setVisible(running)
        self.dl_cancel_btn.setVisible(running)
        self.dl_pause_btn.setEnabled(running)
        self.dl_cancel_btn.setEnabled(running)
        if not running:
            self.dl_delete_btn.setVisible(False)
            self.dl_open_file_btn.setVisible(False)
        if running:
            self._set_pause_button(False)

    def _set_pause_button(self, paused):
        self.dl_pause_btn.setText("继续" if paused else "暂停")
        self.dl_pause_btn.setIcon(icons.pixmap(
            "play" if paused else "pause", 13, theme.TEXT_3, 1.6))

    def _show_result_actions(self):
        """任务结束后显示与结果相关的操作：打开文件 / 删除任务。"""
        self.dl_pause_btn.hide()
        self.dl_cancel_btn.hide()
        d = self._dl
        path = str(getattr(d, "filepath", "") or "") if d is not None else ""
        done = bool(getattr(d, "completed", False))
        self.dl_open_file_btn.setVisible(done and bool(path) and os.path.isfile(path))
        self.dl_delete_btn.setVisible(d is not None)

    def _set_dl_meta(self, text):
        """完成后的长路径也只占一行，避免把页面最小宽度顶大。"""
        full = str(text or "")
        self._dl_meta_full = full
        width = self.dl_meta.width()
        if width <= 0:
            width = 360
        self._dl_meta_width = width
        elided = self.dl_meta.fontMetrics().elidedText(
            full, Qt.ElideMiddle, max(60, width - 2))
        self.dl_meta.setText(elided)
        self.dl_meta.setToolTip(full)

    def _refresh_dl_meta_elide(self):
        """布局/窗口变化后重新按实际宽度省略，避免文字被硬裁切。"""
        full = getattr(self, "_dl_meta_full", "")
        if not full:
            return
        width = self.dl_meta.width()
        if width <= 0 or abs(width - getattr(self, "_dl_meta_width", 0)) < 4:
            return
        self._set_dl_meta(full)

    def _reset_dl_view(self, status_text):
        """清空进度展示；保留 URL 与保存目录，方便同一链接重试。"""
        self.dl_status.setText(status_text)
        self.dl_status.setStyleSheet(
            f"color: {theme.TEXT_MAIN}; background: transparent;")
        self.dl_file_label.setText(_EMPTY)
        self._set_dl_meta("-- / -- · 剩余 --:--")
        self.dl_ring.set_percent(0)
        self.dl_bar.set_ratio(0)
        self.dl_lanes.set_progress(0)
        self.dl_speed_pill.setText("-- MB/s")
        self.dl_done_label.setText("已下载 --")
        self.dl_speed_label.setText("-- MB/s")
        self.dl_chart_speed.setText("-- MB/s")
        self.dl_progress.setValue(0)
        self.dl_open_file_btn.hide()
        self.dl_delete_btn.hide()
        try:
            self._dl_speed_hist = []
            self._dl_peak = 0.0
            self.dl_chart.set_series([])
            self.dl_peak_label.setText("峰值 --")
            self.dl_mirror_status.setText("等待下载任务")
            self.dl_lanes_note.setText(f"{self._dl_conns()} 线程 · 自动分片")
        except Exception:
            pass

    def _update_dl_engine_badge(self):
        """显示当前下载由哪个引擎提供；探测失败回退时明确标注。"""
        pill = getattr(self, "dl_engine_pill", None)
        if pill is None:
            return
        downloader = getattr(self, "_dl", None)
        if downloader is None:
            text, tone = "引擎：内置", "dim"
        elif getattr(downloader, "_delegate", None) is not None:
            text, tone = "引擎：内置（已回退）", "warn"
        else:
            info = getattr(downloader, "engine_info", None)
            if info is not None and getattr(info, "id", "") != "builtin":
                text, tone = f"引擎：{info.name}", "ok"
            else:
                text, tone = "引擎：内置", "dim"
        if pill.text() != text:
            pill.setText(text)
            pill.set_tone(tone)

    def _start_download(self):
        if self._dl_worker is not None and self._dl_worker.isRunning():
            self._set_status("当前已有下载任务进行中", "warn")
            return
        url = self.dl_url_edit.text().strip()
        err = validate_url(url)
        if err:
            self._dl_url_error(err)
            return
        self.dl_url_edit.setStyleSheet(
            "QLineEdit { background: transparent; border: none;"
            f" font-family: Consolas; font-size: {theme.text_size(10)}px;"
            f" color: {theme.TEXT_2}; padding: 0; }}"
            f"QLineEdit:focus {{ color: {theme.TEXT_MAIN}; }}")
        save_dir = self._dl_save_dir()
        conns = self._dl_conns()
        mirror = bool(getattr(self, "dl_mirror_switch", None)
                      and self.dl_mirror_switch.isChecked())
        self._dl = Downloader(
            url, save_dir, max_workers=conns, mirror=mirror)
        self._update_dl_engine_badge()
        self._dl_worker = DownloadWorker(self._dl, self)
        self._dl_worker.done.connect(self._on_dl_worker_done)
        finished_signal = getattr(self._dl_worker, "finished", None)
        if finished_signal is not None:
            finished_signal.connect(
                lambda w=self._dl_worker: self._on_dl_thread_finished(w))
        self._workers.append(self._dl_worker)

        self._dl_speed_hist = []
        self._dl_peak = 0.0
        try:
            self.dl_chart.set_series([])
            self.dl_peak_label.setText("峰值 --")
            self.dl_lanes_note.setText(f"{conns} 线程 · 自动分片")
            self.dl_mirror_note.setText(
                "正在探测镜像并按实测速度选择来源…" if mirror
                else "镜像加速已关闭，将从原始地址下载。")
            self.dl_mirror_status.setText("探测中" if mirror else "直连下载")
        except Exception:
            pass
        self._dl_cancelling = False
        self._set_dl_controls(True)
        self._begin_task("download")
        self._prev_done = 0.0
        self._prev_t = time.time()
        self._activity_at = time.time()
        self._dl_finalized = False
        self._dl_ema = None
        self.dl_progress.setValue(0)
        self.dl_ring.set_percent(0)
        self.dl_bar.set_ratio(0)
        self.dl_lanes.set_progress(0)
        self.dl_speed_pill.setText("连接中")
        self.dl_status.setText("正在连接下载地址…")
        self.dl_status.setStyleSheet(
            f"color: {theme.TEXT_MAIN}; background: transparent;")
        self.dl_file_label.setText("正在获取文件信息…")
        self._set_dl_meta("-- / -- · 剩余 --:--")
        self.dl_done_label.setText("已下载 --")
        self.dl_speed_label.setText("-- MB/s")
        self.dl_chart_speed.setText("-- MB/s")
        open_btn = getattr(self, "dl_open_file_btn", None)
        if open_btn is not None:
            open_btn.hide()

        if self._dl_timer is None:
            self._dl_timer = QTimer(self)
            self._dl_timer.setInterval(500)
            self._dl_timer.timeout.connect(self._tick_download)
        self._dl_timer.start()
        self._set_status("开始下载")
        try:
            self._dl_worker.start()
        except Exception as exc:  # noqa: BLE001 - 线程启动失败也要复位按钮
            self._set_status(f"无法启动下载：{exc}", "error", 6000)
            worker = self._dl_worker
            self._dl_worker = None
            self._on_dl_thread_finished(worker)

    def _dl_url_error(self, message):
        """URL 校验失败：输入框标红并聚焦，而不是只改状态文字。"""
        self.dl_status.setText(str(message))
        self.dl_status.setStyleSheet(
            f"color: {theme.ERROR}; background: transparent;")
        self.dl_url_edit.setStyleSheet(
            "QLineEdit { background: transparent; border: none;"
            f" border-bottom: 1px solid {theme.ERROR};"
            f" font-family: Consolas; font-size: {theme.text_size(10)}px;"
            f" color: {theme.TEXT_MAIN}; padding: 0; }}")
        self.dl_url_edit.setFocus()
        self.dl_url_edit.selectAll()
        self._set_status(str(message), "error", 6000)

    def _on_dl_thread_finished(self, worker=None):
        """下载线程结束：唯一兜底收尾，保证按钮/进度条不会永久卡住。"""
        worker = worker or self._dl_worker
        if worker is not None and worker in self._workers:
            self._workers.remove(worker)
        if worker is self._dl_worker:
            self._dl_worker = None
        if worker is not None:
            try:
                # TaskWorker.finished 表示线程已退出，延迟删除是安全的
                worker.deleteLater()
            except RuntimeError:
                pass
        # done 信号可能因为异常没有送达：在线程结束时补一次收尾
        if not getattr(self, "_dl_finalized", True):
            self._on_dl_finished(getattr(worker, "d", None))

    def _dl_save_dir(self):
        """地址栏只显示目录名，真实路径来自设置 / 默认目录。"""
        configured = (self.settings.get("download_dir", "") or "").strip()
        if not configured:
            return self._default_dir()
        return configured

    def _tick_download(self):
        d = self._dl
        if d is None:
            return
        self._update_dl_engine_badge()
        now = time.time()
        done = d.done_bytes
        total = d.total_size
        dt = now - self._prev_t
        inst = (done - self._prev_done) / dt if dt > 0 and done >= self._prev_done else 0.0
        # 瞬时速率做 EMA 平滑，避免 0~峰值来回跳（借鉴 PCL-CE 基于真实字节数平滑测速）
        if self._dl_ema is None:
            self._dl_ema = inst
        else:
            self._dl_ema = 0.6 * self._dl_ema + 0.4 * inst
        speed = self._dl_ema
        self._prev_done = done
        self._prev_t = now
        if inst > 0:
            self._activity_at = now

        percent = d.percent if total > 0 else 0.0
        if total > 0:
            self._update_task("download", d.percent)
            self.dl_progress.setValue(int(round(d.percent * 10)))
        else:
            self.dl_progress.setValue(0)

        self.dl_ring.set_percent(int(round(percent)))
        self.dl_bar.set_ratio(percent / 100.0)
        workers = getattr(d, "active_workers", 0)
        try:
            segments, lane_total = d.lane_snapshot(16)
        except Exception:
            segments, lane_total = [], 0
        if lane_total > 0 and segments:
            self.dl_lanes.set_segments(segments, lane_total,
                                       lanes=len(segments))
            self.dl_lanes_note.setText(
                f"{len(segments)} 分片 · {workers} 线程")
        else:
            self.dl_lanes.set_progress(int(round(percent)))
            self.dl_lanes_note.setText(f"{workers} 线程 · 自动分片")

        remaining = ((total - done) / speed) if total > 0 and speed > 0 else 0
        eta_text = "--:--"
        if speed >= 1024 and 0 < remaining <= 7 * 86400:
            eta_text = self._fmt_eta(remaining)
        name = getattr(d, "filename", None) or "download.bin"
        self.dl_file_label.setText(self._elide_filename(name))
        self.dl_file_label.setToolTip(name)
        self._set_dl_meta(
            f"{self._fmt_size(done)} / {self._fmt_size(total)}"
            f" · 剩余 {eta_text} · {workers} 线程")
        self.dl_done_label.setText(f"已下载 {self._fmt_size(done)}")
        speed_text = self._fmt_dl_speed(speed)
        self.dl_speed_label.setText(speed_text)
        self.dl_speed_pill.setText(speed_text)
        self.dl_chart_speed.setText(speed_text)

        # 真实速度曲线：以字节/秒记录，按本次峰值归一化
        try:
            self._dl_speed_hist.append(max(0.0, float(speed)))
            if len(self._dl_speed_hist) > 60:
                self._dl_speed_hist = self._dl_speed_hist[-60:]
            peak = max(self._dl_speed_hist + [1.0])
            self._dl_peak = max(self._dl_peak, float(speed))
            self.dl_chart.set_series(
                [min(1.0, value / peak) for value in self._dl_speed_hist])
            self.dl_peak_label.setText(
                f"峰值 {self._fmt_dl_speed(self._dl_peak)}")
            if getattr(d, "mirror_used", False):
                source = getattr(d, "mirror_source", "") or "镜像"
                self.dl_mirror_status.setText("加速已启用")
                self.dl_mirror_note.setText(f"当前来源：{source}")
            else:
                self.dl_mirror_status.setText("直连下载")
                self.dl_mirror_note.setText(
                    "当前未走镜像；如速度不理想，可检查链接是否支持镜像。")
        except Exception:
            pass

        if d.completed:
            self.dl_status.setText("下载完成")
            self.dl_status.setStyleSheet(
                f"color: {theme.MINT}; background: transparent;")
            self.dl_progress.setValue(1000)
            self.dl_ring.set_percent(100)
            self.dl_bar.set_ratio(1.0)
            self.dl_lanes.set_progress(100)
            self.dl_speed_pill.setText("完成")
            # 等线程真正退出后再恢复「开始下载」，避免和收尾线程抢状态
            self.dl_pause_btn.setEnabled(False)
            self.dl_cancel_btn.setEnabled(False)
            self.dl_start_btn.setEnabled(False)
        elif d.error:
            self.dl_status.setText(f"{d.error}")
            self.dl_status.setStyleSheet(
                f"color: {theme.ERROR}; background: transparent;")
            # 出错后仍允许取消收尾；开始按钮等线程结束再恢复（可续传）
            self.dl_pause_btn.setEnabled(False)
            self.dl_cancel_btn.setEnabled(True)
            self.dl_start_btn.setEnabled(False)
        elif d.is_cancelled() or getattr(self, "_dl_cancelling", False):
            self.dl_status.setText("正在取消下载…")
            self.dl_status.setStyleSheet(
                f"color: {theme.WARNING}; background: transparent;")
            self.dl_pause_btn.setEnabled(False)
            self.dl_cancel_btn.setEnabled(False)
            self.dl_start_btn.setEnabled(False)
        elif d.is_paused():
            self._activity_at = now
            self._set_pause_button(True)
            self.dl_status.setText("已暂停（点击「继续」恢复）")
            self.dl_status.setStyleSheet(
                f"color: {theme.WARNING}; background: transparent;")
        elif total > 0 and getattr(d, "probed", False):
            stall = now - self._activity_at
            limit = int(getattr(d, "conn_limit", workers) or workers)
            backoffs = int(getattr(d, "backoff_count", 0) or 0)
            if stall >= 15:
                if backoffs:
                    self.dl_status.setText(
                        f"服务器长时间无响应，已降到 {limit} 条连接重试…")
                else:
                    self.dl_status.setText("已较长时间无进展，可能服务器已断开连接")
                self.dl_status.setStyleSheet(
                    f"color: {theme.ERROR}; background: transparent;")
            elif stall > 2.5:
                hint = f"（已自动重试 {d.retries} 次"
                if backoffs and limit < int(getattr(d, "max_conn", limit)):
                    hint += f"，已降到 {limit} 条连接"
                hint += "）"
                self.dl_status.setText(f"网络波动，正在重连/重试{hint}…")
                self.dl_status.setStyleSheet(
                    f"color: {theme.WARNING}; background: transparent;")
            else:
                text = "正在下载"
                if backoffs and limit < int(getattr(d, "max_conn", limit)):
                    text = f"已降到 {limit} 条连接继续下载"
                if getattr(d, "mirror_used", False):
                    src = getattr(d, "mirror_source", "") or ""
                    host = src.split("//")[-1].split("/")[0] if "//" in src else src
                    text = f"镜像加速：{host}"
                self.dl_status.setText(text)
                self.dl_status.setStyleSheet(
                    f"color: {theme.TEXT_MAIN}; background: transparent;")
                self._set_pause_button(False)
            if not self.dl_pause_btn.isEnabled():
                self.dl_pause_btn.setEnabled(True)
                self.dl_cancel_btn.setEnabled(True)
        else:
            # 探测阶段（还没拿到文件大小）不算停滞；给用户明确状态
            self._activity_at = now
            self.dl_status.setText("正在探测下载源…")
            self.dl_status.setStyleSheet(
                f"color: {theme.TEXT_2}; background: transparent;")
            self._set_pause_button(False)

    def _on_dl_worker_done(self, _result=None):
        worker = self._dl_worker
        self._on_dl_finished(getattr(worker, "d", None))

    def _on_dl_finished(self, downloader=None):
        # 线程已结束，做一次最终状态收尾；重复调用直接跳过
        if getattr(self, "_dl_finalized", False):
            return
        self._dl_finalized = True
        self._dl_cancelling = False
        self._end_task("download")
        d = downloader or self._dl
        if self._dl_timer is not None:
            self._dl_timer.stop()
        self._set_dl_controls(False)
        if getattr(self, "_closing", False):
            return
        self.dl_start_btn.setText("开始下载")
        open_btn = getattr(self, "dl_open_file_btn", None)
        if d is None:
            self._show_result_actions()
            return
        if d.completed:
            self.dl_status.setText("下载完成")
            self.dl_status.setStyleSheet(
                f"color: {theme.MINT}; background: transparent;")
            self.dl_progress.setValue(1000)
            self.dl_ring.set_percent(100)
            self.dl_bar.set_ratio(1.0)
            self.dl_lanes.set_progress(100)
            self.dl_speed_pill.setText("完成")
            if getattr(d, "mirror_used", False):
                src = getattr(d, "mirror_source", "") or ""
                host = src.split("//")[-1].split("/")[0] if "//" in src else src
                self._set_dl_meta(f"已保存到：{d.filepath}（镜像 {host}）")
            else:
                self._set_dl_meta(f"已保存到：{d.filepath}")
            self._set_status(f"下载完成：{d.filename}", "ok")
            self._notify(f"下载完成：{d.filename}", "ok")
            self._notify_desktop("下载完成", d.filename, "ok")
        elif d.error:
            # 探测失败（从未开始下载）时不宜提示"续传"，语义更准确的提示如下
            if getattr(d, "probed", False):
                message = f"{d.error}（可重新点击「开始下载」续传）"
            else:
                message = str(d.error)
            self.dl_status.setText(message)
            self.dl_status.setStyleSheet(
                f"color: {theme.ERROR}; background: transparent;")
            self.dl_speed_pill.setText("已中止")
            if open_btn is not None:
                open_btn.hide()
            self._set_status(message, "error", 6000)
            self._notify(message, "error", 5000)
            self._notify_desktop("下载失败", message, "error")
        elif d.is_cancelled():
            validator = getattr(d, "_validator", lambda: None)()
            resumable = not getattr(d, "_single_mode", False) and bool(validator)
            message = ("下载已取消（进度已保留，可用同一链接续传）"
                       if resumable else
                       "下载已取消（无法安全校验续传，下次将从头开始）")
            self.dl_status.setText(message)
            self.dl_status.setStyleSheet(
                f"color: {theme.TEXT_2}; background: transparent;")
            self.dl_speed_pill.setText("已取消")
            if open_btn is not None:
                open_btn.hide()
            self._set_status(message, "warn", 5000)
            self._notify(message, "warn")
        self._show_result_actions()

    def _open_downloaded_file(self):
        """打开刚下载完成的文件。"""
        d = self._dl
        path = str(getattr(d, "filepath", "") or "") if d is not None else ""
        if not path or not os.path.isfile(path):
            self._set_status("文件不存在或尚未下载完成", "error", 5000)
            self._notify("文件不存在或尚未下载完成", "error")
            return
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                self._set_status("仅支持 Windows 打开文件")
        except Exception as e:
            self._set_status(f"无法打开文件：{e}", "error", 6000)

    def _toggle_pause(self):
        d = self._dl
        if d is None:
            return
        if d.is_paused():
            d.resume()
            self._activity_at = time.time()
            self._prev_t = time.time()
            self._resume_task("download")
            self._set_pause_button(False)
            self._set_status("已继续下载", "ok")
        else:
            d.pause()
            self._activity_at = time.time()
            self._prev_t = time.time()
            self._pause_task("download")
            self._set_pause_button(True)
            self._set_status("已暂停下载（不会因长时间暂停而中断）", "warn")

    def _cancel_download(self):
        d = self._dl
        if d is None:
            return
        self._dl_cancelling = True
        worker = self._dl_worker
        try:
            if worker is not None and hasattr(worker, "cancel"):
                worker.cancel()      # 同时置位 TaskWorker 的取消标志
        except Exception:
            pass
        d.cancel()
        self.dl_pause_btn.setEnabled(False)
        self.dl_cancel_btn.setEnabled(False)
        self.dl_start_btn.setEnabled(False)
        self.dl_status.setText("正在取消下载…")
        self.dl_status.setStyleSheet(
            f"color: {theme.WARNING}; background: transparent;")
        self._set_status("正在取消下载…", "warn")

    def _delete_download_task(self):
        """移除当前任务；可选择同时删除磁盘上的文件与续传状态。"""
        worker = self._dl_worker
        if worker is not None and worker.isRunning():
            self._set_status("请先取消正在进行的下载，再删除任务", "warn")
            return
        d = self._dl
        path = str(getattr(d, "filepath", "") or "") if d is not None else ""
        state_path = path + ".netmeta.json" if path else ""
        box = QMessageBox(self)
        box.setWindowTitle("删除任务")
        box.setIcon(QMessageBox.Question)
        box.setText("确定删除当前下载任务？")
        box.setInformativeText(
            f"文件：{path}\n\n取消勾选可只移除任务，保留文件用于续传。"
            if path else "当前没有已下载的文件。")
        checkbox = QCheckBox("同时删除已下载文件")
        checkbox.setChecked(False)
        if path:
            box.setCheckBox(checkbox)
        box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec() != QMessageBox.Ok:
            return
        if path and checkbox.isChecked():
            for target in (path, state_path):
                if not target:
                    continue
                try:
                    if os.path.isfile(target):
                        os.remove(target)
                except OSError as exc:
                    self._set_status(f"删除文件失败：{exc}", "error", 6000)
                    return
        self._dl = None
        self._dl_finalized = True
        self._set_dl_controls(False)
        self._reset_dl_view("任务已删除")
        self._set_status("任务已删除", "ok")
