"""设置页面：按设计稿 screen-10 重构的偏好设置。"""

import os
import sys
import time
from datetime import datetime

from PySide6.QtCore import QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSizePolicy, QSpinBox, QWidget,
)

import core.theme as theme
from core.paths import get_data_dir, get_log_dir
from core.settings import apply_runtime
from core.version import __version__
from ui.kit import (
    Card, IconButton, Pill, Segmented, Switch, _Toned, dot, ghost_button, hbox,
    hline, ic, lbl, mono, page_head, setting_row, vbox,
)
from ui.responsive import ResponsiveColumns

_APP_NAME = "网络优化助手"
_RELEASES_URL = "https://github.com/schllor/net-optimizer/releases"


def _assets_base():
    """打包后资源解压到 sys._MEIPASS；源码运行时为 src 目录。"""
    return getattr(
        sys, "_MEIPASS",
        os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))))


def _human_size(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return "--"


class _InlineButton(QPushButton, _Toned):
    """设置行右侧的小按钮，颜色按所在卡片表面换算。"""

    def __init__(self, text):
        super().__init__(text)
        self.setFixedHeight(theme.INLINE_HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self._toned_init()
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        self.setStyleSheet(
            "QPushButton { background: transparent;"
            f" color: {t.fg}; border: 1px solid {t.line_strong};"
            " border-radius: 8px;"
            f" font-size: {theme.text_size(9)}px; padding: 0 10px; }}"
            f"QPushButton:hover {{ background-color: {t.hover};"
            f" border-color: {t.mid}; }}")


class _Stepper(QFrame, _Toned):
    """CSS .stepper：- 数值 + 的紧凑步进器，随卡片表面换色。"""

    def __init__(self, spin):
        super().__init__()
        self.setObjectName("setStepper")
        self.setFixedHeight(theme.CONTROL_HEIGHT)
        self._toned_init()

        minus = QPushButton("-")
        minus.setObjectName("stepMinus")
        plus = QPushButton("+")
        plus.setObjectName("stepPlus")
        for button in (minus, plus):
            button.setFixedSize(24, theme.CONTROL_HEIGHT - 2)
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.StrongFocus)
        minus.clicked.connect(lambda: spin.stepBy(-1))
        plus.clicked.connect(lambda: spin.stepBy(1))

        value = lbl(str(spin.value()), 11, theme.TEXT_2, 400, True)
        value.setAlignment(Qt.AlignCenter)
        value.setFixedSize(38, theme.CONTROL_HEIGHT - 2)
        spin.setParent(self)
        spin.hide()
        spin.valueChanged.connect(lambda number: value.setText(str(number)))

        box = hbox(0, (0, 0, 0, 0), self)
        box.addWidget(minus)
        box.addWidget(value)
        box.addWidget(plus)
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        self.setStyleSheet(
            f"QFrame#setStepper {{ border: 1px solid {t.line};"
            " border-radius: 8px; background: transparent; }"
            "QPushButton { background: transparent; border: none;"
            f" color: {t.fg3}; font-family: \"{theme.FONT_MONO}\";"
            f" font-size: {theme.text_size(10)}px; padding: 0 7px; }}"
            f"QPushButton:hover {{ color: {t.fg2}; }}"
            f"QPushButton#stepMinus {{ border-right: 1px solid {t.line}; }}"
            f"QPushButton#stepPlus {{ border-left: 1px solid {t.line}; }}")


class SettingsPageMixin:
    """设置页：读写 data/settings.json，保存后立即生效。"""

    def _create_settings_page(self):
        page = QWidget()
        self.settings_page = page
        self._loading_settings = False
        self._path_row_refs = []
        self._data_size_cache = (0.0, "")
        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.timeout.connect(self._save_settings)

        layout = vbox(14, (0, 0, 0, 0), page)

        reset = ghost_button("恢复默认")
        reset.clicked.connect(self._reset_settings)
        layout.addWidget(page_head(
            "SETTINGS / PREFERENCES",
            "让工具按你的习惯工作。",
            "所有设置仅保存在本机，修改后自动保存并立即生效。",
            [reset]))

        self._build_settings_controls()

        body = ResponsiveColumns(left_stretch=85, right_stretch=150)
        layout.addWidget(body, 1)
        body.add_left(self._settings_pref_card(), 85)

        right = body.right
        right.addWidget(self._settings_download_card())
        right.addWidget(self._settings_engine_card())
        right.addWidget(self._settings_about_card())
        right.addWidget(self._settings_privacy_card(), 1)

        self._load_settings_into_form()

    # ---------------------------------------------------------------- 控件
    def _build_settings_controls(self):
        self.set_appearance = Segmented(["深色", "浅色", "跟随系统"], 0)
        self.set_server_mode = Segmented(["自动", "自定义"], 0)
        self.set_server_url = QLineEdit()
        self.set_server_url.setPlaceholderText(
            "如 https://speed.example.edu.cn/ 或 /cli.json（留空则自动）")
        self.set_server_url.setClearButtonEnabled(True)
        self.set_server_url.setFixedHeight(theme.CONTROL_HEIGHT)
        self.set_server_url.setMinimumWidth(140)
        self.set_server_url.setMaximumWidth(320)
        self.set_server_url.setSizePolicy(
            QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.set_ignore_proxy = Switch(True)
        self.set_data_cap = self._spin(100, 2000, 300)
        self.set_data_cap.setSingleStep(50)

        self.set_animations = Switch(True)
        self.set_native_api = Switch(True)
        self.set_traffic_vpn = Switch(False)
        self.set_tray = Switch(True)
        self.set_close_tray = Switch(False)
        self.set_notify_network = Switch(True)

        self.set_speed_dl = self._spin(3, 30, 8)
        self.set_speed_ul = self._spin(3, 20, 6)
        self.set_dns_rounds = self._spin(1, 6, 3)
        self.set_history_limit = self._spin(5, 100, 20)
        self.set_history_days = self._spin(0, 365, 0)
        self.set_history_days.setSingleStep(30)
        self.set_history_days.setToolTip("0 表示只按条数保留，不按时间清理")
        self.set_dl_conn = self._spin(1, 16, 8)
        self.set_dl_conn.setToolTip(
            "下载器最多同时使用的连接数；从 4 路起步，按网速自动增加。\n"
            "部分站点并发过高会限流（403/429），遇到时可调低。")
        self.set_download_mirror = Switch(True)
        self.set_download_mirror.setToolTip(
            "启用后会把下载链接发送给镜像站点做测速；关闭则只从原始地址下载")

        # 引擎选择：auto 由注册表决定；外部失败会自动回退内置。
        self.set_download_engine = Segmented(["自动", "aria2", "内置"], 0)
        self.set_speed_engine = Segmented(["自动", "外部", "内置"], 0)
        self.set_dns_engine = Segmented(["自动", "外部", "内置"], 0)
        self.set_chart_engine = Segmented(["自动", "外部", "内置"], 0)
        self.set_engine_install = Switch(True)

        self.set_download_dir = QLineEdit()
        self.set_download_dir.setPlaceholderText(
            os.path.join(get_data_dir(), "downloads"))
        self.set_report_dir = QLineEdit()
        self.set_report_dir.setPlaceholderText(
            os.path.join(get_data_dir(), "reports"))

        for spin in (self.set_speed_dl, self.set_speed_ul, self.set_dns_rounds,
                     self.set_history_limit, self.set_history_days,
                     self.set_dl_conn, self.set_data_cap):
            spin.valueChanged.connect(self._schedule_settings_save)
        for switch in (self.set_animations, self.set_native_api,
                       self.set_traffic_vpn, self.set_tray,
                       self.set_close_tray, self.set_notify_network,
                       self.set_download_mirror, self.set_ignore_proxy):
            switch.toggled.connect(self._schedule_settings_save)
        for edit in (self.set_download_dir, self.set_report_dir,
                     self.set_server_url):
            edit.textChanged.connect(self._schedule_settings_save)
        for seg in (self.set_download_engine, self.set_speed_engine,
                    self.set_dns_engine, self.set_chart_engine):
            seg.currentChanged.connect(self._schedule_settings_save)
        self.set_engine_install.toggled.connect(self._schedule_settings_save)
        self.set_server_mode.currentChanged.connect(
            self._schedule_settings_save)
        self.set_appearance.currentChanged.connect(
            self._on_appearance_selected)

    @staticmethod
    def _spin(low, high, value):
        """数值来源：由外层的设计稿步进器调整并显示。"""
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setValue(value)
        spin.setButtonSymbols(QSpinBox.NoButtons)
        spin.setAccelerated(True)
        return spin

    def _stepper(self, spin):
        """CSS .stepper：- 数值 + 的紧凑步进器（颜色随卡片表面换算）。"""
        return _Stepper(spin)

    # ---------------------------------------------------------------- 分组
    @staticmethod
    def _set_head(number, title):
        head = QWidget()
        box = hbox(8, (0, 0, 0, 0), head)
        box.addWidget(mono(number, 8, theme.TEXT_4))
        box.addWidget(lbl(title, 10, theme.TEXT_2, 600))
        box.addStretch()
        return head

    @staticmethod
    def _set_row(title, desc=None, control=None, desc_widget=None):
        """CSS .set-row：统一的 44px 设置行（标题+说明 / 右侧控件）。"""
        return setting_row(title, desc, control, desc_widget)

    def _section(self, number, title, rows, first=False):
        """CSS .set-section：分组标题 + 带细线分隔的若干设置行。"""
        section = QWidget()
        box = vbox(0, (0, 0, 0, 0), section)
        if not first:
            box.addSpacing(7)
            box.addWidget(hline())
            box.addSpacing(7)
        box.addWidget(self._set_head(number, title))
        for row in rows:
            box.addSpacing(1)
            box.addWidget(hline())
            box.addWidget(row)
        return section

    # ---------------------------------------------------------------- 左列
    def _settings_pref_card(self):
        card = Card(16, 0)

        head = hbox(12, (0, 0, 0, 14))
        head.addWidget(lbl("偏好设置", 11, theme.TEXT_MAIN, 600))
        head.addStretch()
        head.addWidget(mono("AUTO SAVE", 8, theme.TEXT_4, 0.8))
        card.add_layout(head)

        card.body.addWidget(self._section("01", "外观", [
            self._set_row(
                "外观模式",
                "深色 / 浅色 / 跟随系统",
                self.set_appearance),
        ], first=True))
        card.body.addWidget(self._section("02", "常规", [
            self._set_row("界面动效", "图表与状态切换的过渡动画",
                          self.set_animations),
            self._set_row("优先系统原生接口", "WlanAPI / IP Helper，失败自动回退",
                          self.set_native_api),
            self._set_row("启用系统托盘", "在任务栏通知区显示图标与快捷菜单",
                          self.set_tray),
            self._set_row("关闭时最小化到托盘", "下载或诊断可继续在后台运行",
                          self.set_close_tray),
            self._set_row("网络状态变化提醒", "断网或恢复连接时显示系统通知",
                          self.set_notify_network),
        ]))
        card.body.addWidget(self._section("03", "网络", [
            self._set_row("DNS 测试轮数", "轮数越多，择优结果越稳定",
                          self._stepper(self.set_dns_rounds)),
            self._set_row("实时网速包含 VPN", "统计 VPN 隧道接口的流量",
                          self.set_traffic_vpn),
        ]))
        card.body.addWidget(self._section("04", "测速", [
            self._set_row("下载测速时长", "上限；智能模式会按流量预算提前结束",
                          self._stepper(self.set_speed_dl)),
            self._set_row("上传测速时长", "上限；上行慢时可能提前结束",
                          self._stepper(self.set_speed_ul)),
            self._set_row("测速节点", "自动探测延迟最低的公共 LibreSpeed 节点",
                          self.set_server_mode),
            self._set_row("自定义节点地址", "支持根地址或 cli.json",
                          self.set_server_url),
            self._set_row("忽略系统代理", "测速直连，避免 VPN/代理扭曲结果",
                          self.set_ignore_proxy),
            self._set_row("单次流量上限", "下载与上传合计约 300MB，高速链路可能略超",
                          self._stepper(self.set_data_cap)),
        ]))
        card.body.addWidget(self._section("05", "高级", [
            self._set_row("历史记录保留", "每个类别最多保留的条数",
                          self._stepper(self.set_history_limit)),
            self._set_row("按天数清理历史", "0 表示不按时间清理",
                          self._stepper(self.set_history_days)),
            self._set_row("管理员权限", "未提权时修复会提示需要管理员权限的项",
                          self._admin_action()),
        ]))

        card.body.addStretch(1)
        footer = hbox(12, (0, 14, 0, 0))
        self.settings_footer = mono(self._config_footer(), 8, theme.TEXT_4, 0.8)
        footer.addWidget(self.settings_footer)
        footer.addStretch()
        self.settings_hint = mono("", 8, theme.TEXT_4, 0.4)
        footer.addWidget(self.settings_hint)
        card.body.addLayout(footer)
        return card

    def _admin_action(self):
        """管理员状态：已提权显示状态胶囊，未提权提供重启入口。"""
        if bool(self._is_admin_now()):
            return Pill("已启用", "ok", "ok", small=True)
        button = self._inline_button("以管理员重启")
        button.clicked.connect(self._request_admin_relaunch)
        return button

    def _config_footer(self):
        stamp = datetime.now()
        try:
            stamp = datetime.fromtimestamp(os.path.getmtime(self.settings.path))
        except OSError:
            pass
        return (f"配置版本 {stamp.strftime('%Y.%m')}"
                f" · 最后修改 {stamp.strftime('%H:%M')}")

    # ---------------------------------------------------------------- 右列
    def _settings_download_card(self):
        card = Card(16, 0)
        card.body.addWidget(self._section("06", "下载", [
            self._set_row("默认线程数", "建议 8–16，过高可能被限速",
                          self._stepper(self.set_dl_conn)),
            self._set_row("镜像加速", "大文件会探测第三方镜像；关闭后仅用原始地址",
                          self.set_download_mirror),
            self._path_row("保存位置", self.set_download_dir,
                           os.path.join(get_data_dir(), "downloads")),
            self._path_row("报告导出位置", self.set_report_dir,
                           os.path.join(get_data_dir(), "reports")),
        ], first=True))
        return card

    def _settings_engine_card(self):
        card = Card(16, 0)
        card.body.addWidget(self._section("07", "引擎", [
            self._set_row("下载引擎", "aria2 可用时优先；失败自动回退内置",
                          self.set_download_engine),
            self._set_row("测速引擎", "外部 = LibreSpeed / Ookla；无实时曲线",
                          self.set_speed_engine),
            self._set_row("DNS 引擎", "外部 = dnspython（EDNS / DoH / IPv6）",
                          self.set_dns_engine),
            self._set_row("图表引擎", "外部 = pyqtgraph；需完整构建",
                          self.set_chart_engine),
            self._set_row("允许下载引擎", "首次安装会弹出许可与校验确认",
                          self.set_engine_install),
        ], first=True))

        status = hbox(8, (0, 12, 0, 0))
        self.engine_status_label = lbl("引擎状态未检测", 8, theme.TEXT_3)
        self.engine_status_label.setWordWrap(True)
        status.addWidget(self.engine_status_label, 1)
        status.addWidget(self._inline_button("检测", self._detect_engines))
        status.addWidget(
            self._inline_button("下载引擎", self._install_missing_engines))
        card.body.addLayout(status)
        return card

    def _load_engine_choice(self, seg, key, values, aliases=None):
        aliases = aliases or {}
        raw = str(self.settings.get(key, "auto") or "auto").strip().lower()
        index = aliases.get(raw)
        if index is None:
            index = values.index(raw) if raw in values else 0
        seg.set_current(index, force=True)

    def _detect_engines(self):
        try:
            from core.engines import engine_status, refresh
            refresh()
            rows = engine_status()
        except Exception as exc:  # noqa: BLE001 - 检测失败只影响提示文案
            self.engine_status_label.setText(f"检测失败：{exc}")
            return
        parts = []
        seen = set()
        for row in rows:
            key = (row["capability"], row["id"])
            if key in seen:
                continue
            seen.add(key)
            state = (row["version"] or "可用") if row["available"] else (
                row.get("reason") or "未安装")
            parts.append(f"{row['name']}：{state}")
        self.engine_status_label.setText(" · ".join(parts))

    def _install_missing_engines(self):
        if not self.settings.get_bool("engine_allow_install", True):
            QMessageBox.information(
                self, "下载引擎", "已关闭引擎下载，请先开启「允许下载引擎」。")
            return
        if not self.settings.get_bool("engine_install_consented", False):
            reply = QMessageBox.question(
                self, "下载引擎",
                "将从官方 GitHub 下载 aria2c 与 LibreSpeed CLI（约 6MB）。\n"
                "aria2c：GPL-2.0+；LibreSpeed CLI：LGPL-3.0。\n"
                "安装前会校验 SHA-256，失败自动回退内置。是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply != QMessageBox.Yes:
                return
            self.settings.update({"engine_install_consented": True})
        from ui.workers import EngineInstallWorker
        worker = EngineInstallWorker(["aria2", "librespeed"], self)
        worker.progress.connect(
            lambda _pct, text: self.engine_status_label.setText(text))
        worker.done.connect(self._on_engines_installed)
        self._start_worker(worker)

    def _on_engines_installed(self, result):
        self._detect_engines()
        if not isinstance(result, dict):
            return
        failed = result.get("failed") or []
        if failed:
            self._set_status(
                "部分引擎安装失败：" + "、".join(
                    f"{name}（{msg}）" for name, msg in failed),
                "error", 6000)
        elif result.get("installed"):
            self._set_status("引擎安装完成", "ok")

    def _path_row(self, title, edit, empty_text):
        label = lbl("", 8, theme.TEXT_3)
        label.setToolTip(edit.text().strip())
        button = self._inline_button("更改")
        button.clicked.connect(
            lambda: self._pick_settings_dir(edit, label, empty_text))
        default = self._inline_button("默认")
        default.setToolTip("清除自定义目录，恢复默认保存位置")
        default.clicked.connect(
            lambda: self._clear_settings_dir(edit, label, empty_text))
        controls = hbox(6, (0, 0, 0, 0))
        controls.addWidget(button)
        controls.addWidget(default)
        row = self._set_row(title, control=controls, desc_widget=label)
        edit.setParent(row)
        edit.hide()
        self._path_row_refs.append((edit, label, empty_text))
        self._set_path_text(label, edit.text().strip(), empty_text)
        return row

    def _inline_button(self, text, on_click=None):
        """CSS .btn.ghost.sm 贴在设置行右侧的小按钮。"""
        button = _InlineButton(text)
        if on_click is not None:
            button.clicked.connect(on_click)
        return button

    @staticmethod
    def _set_path_text(label, path, empty_text):
        text = path or empty_text
        if len(text) > 26:
            text = "…" + text[-25:]
        label.setText(text)
        label.setToolTip(path or empty_text)

    def _settings_about_card(self):
        card = Card(16, 0, tone=theme.INK)
        row = hbox(13, (0, 0, 0, 0))
        row.addWidget(self._app_icon(58, 14))

        info = vbox(0, (0, 0, 0, 0))
        info.addWidget(lbl(_APP_NAME, 13, theme.TEXT_MAIN, 600))
        version = mono(f"VERSION {__version__}", 9, theme.TEXT_3)
        version.setContentsMargins(0, 5, 0, 0)
        info.addWidget(version)
        state = hbox(6, (0, 8, 0, 0))
        state.addWidget(dot("ok"))
        state.addWidget(lbl("本机版本", 9, theme.TEXT_2))
        state.addStretch()
        info.addLayout(state)
        row.addLayout(info, 1)

        refresh = IconButton("refresh", 32, 14, theme.TEXT_3)
        refresh.setToolTip("打开项目发布页")
        refresh.clicked.connect(self._check_updates)
        row.addWidget(refresh, 0, Qt.AlignTop)
        card.body.addLayout(row)

        buttons = hbox(8, (0, 14, 0, 0))
        check = ghost_button("打开发布页")
        check.clicked.connect(self._check_updates)
        changelog = ghost_button("更新日志")
        changelog.clicked.connect(self._show_changelog)
        buttons.addWidget(check, 1)
        buttons.addWidget(changelog, 1)
        card.body.addLayout(buttons)
        return card

    @staticmethod
    def _app_icon(size, radius):
        pixmap = QPixmap(os.path.join(
            _assets_base(), "assets", "icons", "app.png"))
        if pixmap.isNull():
            frame = QFrame()
            frame.setObjectName("settingsAppIcon")
            frame.setFixedSize(size, size)
            frame.setStyleSheet(
                f"QFrame#settingsAppIcon {{ background: #000;"
                f" border: 1px solid {theme.LINE_STRONG};"
                f" border-radius: {radius}px; }}")
            box = vbox(0, (0, 0, 0, 0), frame)
            box.setAlignment(Qt.AlignCenter)
            box.addWidget(ic("wifi", 24, theme.TEXT_2), 0, Qt.AlignCenter)
            return frame

        pixmap = pixmap.scaled(size, size, Qt.KeepAspectRatioByExpanding,
                               Qt.SmoothTransformation)
        left = max(0, (pixmap.width() - size) // 2)
        top = max(0, (pixmap.height() - size) // 2)
        pixmap = pixmap.copy(left, top, size, size)

        rounded = QPixmap(size, size)
        rounded.fill(Qt.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
        painter.setClipPath(clip)
        painter.drawPixmap(0, 0, pixmap)
        painter.setClipping(False)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        painter.drawRoundedRect(
            QRectF(0.5, 0.5, size - 1, size - 1), radius, radius)
        painter.end()

        label = QLabel()
        label.setFixedSize(size, size)
        label.setPixmap(rounded)
        return label

    def _settings_privacy_card(self):
        card = Card(16, 0)

        head = hbox(12, (0, 0, 0, 14))
        head.addWidget(lbl("数据与隐私", 11, theme.TEXT_MAIN, 600))
        head.addStretch()
        head.addWidget(Pill("仅本地", "ok", "ok", small=True))
        card.body.addLayout(head)

        card.body.addWidget(hline())
        self._data_size_label = mono(self._data_size_text(), 9, theme.TEXT_MAIN)
        card.body.addWidget(self._privacy_row(
            "网络记录", widget=self._data_size_label))
        card.body.addWidget(hline())
        card.body.addWidget(self._privacy_row("上传云端", "从不"))
        card.body.addWidget(hline())
        card.body.addWidget(self._privacy_row(
            "日志文件", widget=self._inline_button(
                "打开目录", self._open_log_dir)))

        note = lbl("SSID、MAC 地址与测速记录均只写入本机数据目录，不会上传。",
                   9, theme.TEXT_3, 400, False, 0, wrap=True)
        note.setContentsMargins(0, 10, 0, 0)
        card.body.addWidget(note)
        card.body.addStretch(1)
        return card

    @staticmethod
    def _privacy_row(key, value=None, widget=None):
        row = QWidget()
        row.setMinimumHeight(36)
        box = hbox(10, (0, 6, 0, 6), row)
        box.setAlignment(Qt.AlignVCenter)
        box.addWidget(lbl(key, 9, theme.TEXT_3))
        box.addStretch()
        if widget is not None:
            box.addWidget(widget)
        else:
            box.addWidget(mono(value or "--", 9, theme.TEXT_MAIN))
        return row

    def _data_size_text(self):
        """数据目录占用：排除 downloads/（可能很大），结果缓存 60 秒。"""
        now = time.monotonic()
        cached_at, cached = getattr(self, "_data_size_cache", (0.0, ""))
        if cached and now - cached_at < 60.0:
            return cached
        try:
            total = 0
            base = get_data_dir()
            skip = os.path.join(base, "downloads")
            for root, dirs, files in os.walk(base):
                if os.path.abspath(root) == os.path.abspath(skip):
                    dirs[:] = []
                    continue
                dirs[:] = [d for d in dirs
                           if os.path.join(root, d) != skip]
                for name in files:
                    try:
                        total += os.path.getsize(os.path.join(root, name))
                    except OSError:
                        pass
            text = _human_size(total)
        except Exception:
            text = "--"
        self._data_size_cache = (now, text)
        return text

    def _refresh_settings_summary(self):
        """切回设置页时刷新占用与配置时间，避免展示启动时的旧数据。"""
        # 若有尚未落盘的自动保存，先立即写盘再回填表单，避免把用户刚改的值刷掉
        timer = getattr(self, "_settings_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
            self._save_settings()
        label = getattr(self, "_data_size_label", None)
        if label is not None:
            label.setText(self._data_size_text())
        footer = getattr(self, "settings_footer", None)
        if footer is not None:
            footer.setText(self._config_footer())

    # ---------------------------------------------------------------- 行为
    def _pick_settings_dir(self, edit, label=None, empty_text="系统默认目录"):
        start = edit.text().strip() or os.path.expanduser("~")
        path = QFileDialog.getExistingDirectory(self, "选择文件夹", start)
        if not path:
            return
        edit.setText(path)
        if label is not None:
            self._set_path_text(label, path, empty_text)
        self._set_status(f"已选择目录：{path}", "ok")

    def _clear_settings_dir(self, edit, label=None, empty_text="系统默认目录"):
        """把自定义目录清空，恢复默认保存位置。"""
        edit.clear()
        if label is not None:
            self._set_path_text(label, "", empty_text)
        self._set_status("已恢复默认保存位置", "ok")

    def _sync_path_labels(self):
        for edit, label, empty_text in getattr(self, "_path_row_refs", []):
            self._set_path_text(label, edit.text().strip(), empty_text)

    def _check_updates(self):
        """打开项目发布页；不在本地伪造“已是最新版本”。"""
        try:
            opened = QDesktopServices.openUrl(QUrl(_RELEASES_URL))
            if opened:
                self._set_status("已打开项目发布页，可在页面查看最新版本")
            else:
                self._set_status(f"请手动访问：{_RELEASES_URL}")
        except Exception:
            self._set_status(f"请手动访问：{_RELEASES_URL}")

    def _show_changelog(self):
        try:
            opened = QDesktopServices.openUrl(QUrl(_RELEASES_URL))
            if opened:
                self._set_status("已打开更新日志（项目发布页）")
            else:
                self._set_status(f"请手动访问：{_RELEASES_URL}")
        except Exception:
            self._set_status(f"请手动访问：{_RELEASES_URL}")

    def _open_log_dir(self):
        try:
            path = get_log_dir()
            os.makedirs(path, exist_ok=True)
            os.startfile(path)  # type: ignore[attr-defined]
            self._set_status("已打开日志目录")
        except Exception as e:
            self._set_status(f"无法打开日志目录：{e}")

    def _load_settings_into_form(self):
        """把当前设置回填到控件；异常类型不会中断页面创建。"""
        self._loading_settings = True
        try:
            self.set_download_dir.setText(
                str(self.settings.get("download_dir", "") or ""))
            self.set_report_dir.setText(
                str(self.settings.get("report_dir", "") or ""))
            self.set_speed_dl.setValue(
                self.settings.get_int("speed_dl_seconds", 8, 3, 30))
            self.set_speed_ul.setValue(
                self.settings.get_int("speed_ul_seconds", 6, 3, 20))
            self.set_dns_rounds.setValue(
                self.settings.get_int("dns_rounds", 3, 1, 6))
            self.set_history_limit.setValue(
                self.settings.get_int("history_limit", 20, 5, 100))
            self.set_history_days.setValue(
                self.settings.get_int("history_retention_days", 0, 0, 3650))
            self.set_dl_conn.setValue(
                self.settings.get_int("download_connections", 8, 1, 16))
            self.set_data_cap.setValue(
                self.settings.get_int("speed_data_cap_mb", 300, 100, 2000))
            self.set_appearance.set_current(self._appearance_index(), force=True)
            self.set_server_mode.set_current(
                1 if str(self.settings.get("speed_server_mode", "auto"))
                == "custom" else 0)
            self.set_server_url.setText(
                str(self.settings.get("speed_server_url", "") or ""))
            self.set_ignore_proxy.setChecked(
                self.settings.get_bool("speed_ignore_proxy", True))
            self.set_animations.setChecked(
                self.settings.get_bool("animations", True))
            self.set_native_api.setChecked(
                self.settings.get_bool("native_api", True))
            self.set_traffic_vpn.setChecked(
                self.settings.get_bool("traffic_include_vpn", False))
            self.set_download_mirror.setChecked(
                self.settings.get_bool("download_mirror", True))
            self._load_engine_choice(
                self.set_download_engine, "download_engine",
                ("auto", "aria2", "builtin"))
            self._load_engine_choice(
                self.set_speed_engine, "speed_engine",
                ("auto", "external", "builtin"),
                aliases={"librespeed": 1, "ookla": 1})
            self._load_engine_choice(
                self.set_dns_engine, "dns_engine",
                ("auto", "external", "builtin"),
                aliases={"dnspython": 1})
            self._load_engine_choice(
                self.set_chart_engine, "chart_engine",
                ("auto", "external", "builtin"),
                aliases={"pyqtgraph": 1, "painter": 2})
            self.set_engine_install.setChecked(
                self.settings.get_bool("engine_allow_install", True))
            self.set_tray.setChecked(
                self.settings.get_bool("tray_enabled", True))
            self.set_close_tray.setChecked(
                self.settings.get_bool("close_to_tray", False))
            self.set_notify_network.setChecked(
                self.settings.get_bool("notify_network_change", True))
        finally:
            self._loading_settings = False
        self._sync_path_labels()
        self._apply_animation_setting()

    def _schedule_settings_save(self, *_args):
        """控件变更后 400ms 自动保存，避免误以为已保存而丢配置。"""
        if getattr(self, "_loading_settings", False):
            return
        hint = getattr(self, "settings_hint", None)
        if hint is not None:
            hint.setText("保存中…")
            hint.setStyleSheet(
                f"color: {theme.resolve(theme.TEXT_3, theme.PAPER_TONE)};"
                " background: transparent;")
        self._settings_timer.start(400)

    def _collect_settings(self):
        return {
            "download_dir": self.set_download_dir.text().strip(),
            "report_dir": self.set_report_dir.text().strip(),
            "speed_dl_seconds": self.set_speed_dl.value(),
            "speed_ul_seconds": self.set_speed_ul.value(),
            "dns_rounds": self.set_dns_rounds.value(),
            "history_limit": self.set_history_limit.value(),
            "history_retention_days": self.set_history_days.value(),
            "download_connections": self.set_dl_conn.value(),
            "speed_data_cap_mb": self.set_data_cap.value(),
            "speed_server_mode": ("custom" if self.set_server_mode.current()
                                  else "auto"),
            "speed_server_url": self.set_server_url.text().strip(),
            "speed_ignore_proxy": self.set_ignore_proxy.isChecked(),
            "download_mirror": self.set_download_mirror.isChecked(),
            "download_engine": ("auto", "aria2", "builtin")[
                self.set_download_engine.current()],
            "speed_engine": ("auto", "external", "builtin")[
                self.set_speed_engine.current()],
            "dns_engine": ("auto", "external", "builtin")[
                self.set_dns_engine.current()],
            "chart_engine": ("auto", "external", "builtin")[
                self.set_chart_engine.current()],
            "engine_allow_install": self.set_engine_install.isChecked(),
            "animations": self.set_animations.isChecked(),
            "native_api": self.set_native_api.isChecked(),
            "traffic_include_vpn": self.set_traffic_vpn.isChecked(),
            "tray_enabled": self.set_tray.isChecked(),
            "close_to_tray": self.set_close_tray.isChecked(),
            "notify_network_change": self.set_notify_network.isChecked(),
        }

    def _save_settings(self):
        if getattr(self, "_loading_settings", False):
            return
        values = self._collect_settings()
        if not self.settings.update(values):
            self.settings_hint.setText("保存失败，请查看权限")
            self.settings_hint.setStyleSheet(
                f"color: {theme.resolve(theme.ERROR, theme.PAPER_TONE)};"
                " background: transparent;")
            self._set_status(
                f"设置保存失败：{self.settings.last_error}", "error", 6000)
            return

        apply_runtime(self.settings)
        self._apply_history_limit()
        self._apply_history_retention()
        self.traffic.set_include_vpn(values["traffic_include_vpn"])
        self._apply_animation_setting()
        apply_tray = getattr(self, "_apply_tray_settings", None)
        if callable(apply_tray):
            apply_tray()
        self.settings_hint.setText(
            f"已自动保存 {datetime.now().strftime('%H:%M')}")
        self.settings_hint.setStyleSheet(
            f"color: {theme.resolve(theme.SUCCESS, theme.PAPER_TONE)};"
            " background: transparent;")
        self.settings_footer.setText(self._config_footer())
        self._set_status("设置已保存", "ok")

    def _reset_settings(self):
        reply = QMessageBox.question(
            self, "恢复默认设置",
            "将恢复所有设置（包含窗口位置、托盘开关与历史保留策略）。\n"
            "历史记录本身不会被删除。是否继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        if self.settings.reset():
            self._load_settings_into_form()
            apply_runtime(self.settings)
            self._apply_history_limit()
            self.traffic.set_include_vpn(
                self.settings.get_bool("traffic_include_vpn", False))
            self._apply_animation_setting()
            apply_tray = getattr(self, "_apply_tray_settings", None)
            if callable(apply_tray):
                apply_tray()
            self.settings_hint.setText("已恢复默认设置")
            self.settings_hint.setStyleSheet(
                f"color: {theme.resolve(theme.SUCCESS, theme.PAPER_TONE)};"
                " background: transparent;")
            self.settings_footer.setText(self._config_footer())
            self._set_status("已恢复默认设置", "ok")
            preference = str(self.settings.get("appearance", "dark") or "dark")
            if theme.resolve_preference(preference) != theme.current_scheme():
                # 恢复默认可能把浅色/跟随系统改回深色；下一轮事件循环再重建，
                # 避免在按钮回调里立即销毁当前页面。
                QTimer.singleShot(
                    0, lambda p=preference: self.apply_appearance(
                        p, persist=False))
        else:
            self.settings_hint.setText("恢复默认失败")
            self.settings_hint.setStyleSheet(
                f"color: {theme.resolve(theme.ERROR, theme.PAPER_TONE)};"
                " background: transparent;")
            self._set_status(
                f"恢复默认失败：{self.settings.last_error}", "error", 6000)

    def _appearance_index(self):
        pref = str(self.settings.get("appearance", "dark") or "dark")
        return {"light": 1, "system": 2}.get(pref, 0)

    def _on_appearance_selected(self, index):
        """外观即时生效：保存 → 应用配色 → 重建窗口。"""
        if getattr(self, "_loading_settings", False):
            return
        preference = {0: "dark", 1: "light", 2: "system"}.get(index, "dark")
        apply_appearance = getattr(self, "apply_appearance", None)
        if not callable(apply_appearance):
            return
        ok = apply_appearance(preference)
        if ok is False and getattr(self, "set_appearance", None) is not None:
            # 切换被拒绝（有任务在跑）：把分段选择器退回当前真实值
            self.set_appearance.set_current(self._appearance_index(), force=True)

    def _apply_animation_setting(self):
        bar = getattr(self, "comet_bar", None)
        if bar is not None:
            bar.set_animations_enabled(
                self.settings.get_bool("animations", True))

    def _export_report_dialog(self, doc):
        """弹出保存对话框导出报告；成功返回路径，取消/失败返回空串。"""
        from core.report import default_filename, export

        default = default_filename(
            doc, directory=self.settings.get("report_dir") or None)
        path, selected = QFileDialog.getSaveFileName(
            self, "导出报告", default,
            "Markdown (*.md);;纯文本 (*.txt);;JSON (*.json)")
        if not path:
            return ""
        # 用户只选了格式、没改文件名时，按所选格式补正扩展名
        ext = {"Markdown (*.md)": ".md",
               "纯文本 (*.txt)": ".txt",
               "JSON (*.json)": ".json"}.get(selected)
        if ext and os.path.splitext(path)[1].lower() != ext:
            path = os.path.splitext(path)[0] + ext
        try:
            saved = export(doc, path)
        except Exception as e:  # noqa: BLE001 - 导出失败要明确提示
            self._set_status(f"导出失败：{e}", "error", 6000)
            self._notify(f"导出失败：{e}", "error", 5000)
            return ""
        self._set_status(f"报告已保存：{saved}", "ok")
        self._notify(f"报告已保存：{os.path.basename(saved)}", "ok")
        return saved
