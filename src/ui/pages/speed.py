"""网速测试页：仪表读数 + 本次结果 / 链路质量 / 最近 7 次，对应设计稿 screen-04。"""

import math
from collections import deque
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget

import core.theme as theme
from core.engines import create_chart
from core.version import __version__
from ui.kit import (
    Bars, Card, Gauge, MiniGrid, Pill, Segmented, card_head, font,
    ghost_button, hbox, hline, ic, lbl, mono, page_head, primary_button, vbox,
)
from ui.responsive import ResponsiveColumns
from ui.workers import SpeedTestWorker, worker_running


def _recolor(label, color):
    """只改颜色；字号由 kit/全局字体阶统一管理。"""
    label.setStyleSheet(
        f"color: {theme.resolve(color, theme.tone_of(label))};"
        " background: transparent;")


class _SpeedGauge(Gauge):
    """复用 kit 仪表的弧线 / 刻度 / 指针绘制，中央读数改由真实数据标签显示。"""

    def __init__(self, parent=None):
        super().__init__(1000, parent)
        self.center = QWidget(self)
        self.center.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        box = vbox(0, (0, 0, 0, 0), self.center)
        self.value_label = lbl("0.0", 62, theme.PAPER, 600, False, -3.7,
                               align=Qt.AlignHCenter | Qt.AlignBottom)
        self.value_label.setFixedHeight(64)
        box.addWidget(self.value_label)
        self.unit_label = lbl("MBPS · DOWNLOAD", 9, theme.TEXT_3, 400, True, 1.44,
                              align=Qt.AlignCenter)
        self.unit_label.setContentsMargins(0, 11, 0, 0)
        box.addWidget(self.unit_label)
        pill_row = hbox(0, (0, 12, 0, 0))
        pill_row.setAlignment(Qt.AlignHCenter)
        self.pill = Pill("等待测速", "ok", "ok")
        pill_row.addWidget(self.pill)
        box.addLayout(pill_row)
        self.center.setFixedSize(340, 128)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width, height = self.width(), self.height()
        self.center.move((width - self.center.width()) // 2,
                         int(height * 0.52) - self.center.height() // 2)

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width, height = self.width(), self.height()
        scale = min(width / 460.0, height / 260.0)
        painter.translate((width - 460 * scale) / 2.0,
                          (height - 260 * scale) / 2.0)
        painter.scale(scale, scale)

        cx, cy = 230.0, 230.0
        arc_rect = QRectF(cx - 190, cy - 190, 380, 380)

        painter.setPen(QPen(QColor(tone.track), 2))
        painter.drawArc(arc_rect, 0, 180 * 16)

        ratio = min(1.0, self._value / self._max) if self._max else 0.0
        pen = QPen(QColor(tone.fg), 2)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawArc(arc_rect, 180 * 16, -int(ratio * 180 * 16))

        # 刻度：25 根，每 4 根加亮
        for index in range(25):
            angle = math.radians(-90 + index * 7.5)
            radius = 173 if index % 4 == 0 else 180
            painter.setPen(QPen(
                QColor(tone.mid if index % 4 == 0 else tone.track), 1))
            painter.drawLine(
                QPointF(cx + radius * math.sin(angle),
                        cy - radius * math.cos(angle)),
                QPointF(cx + 188 * math.sin(angle),
                        cy - 188 * math.cos(angle)))

        needle = math.radians(-90 + ratio * 180)
        pen = QPen(QColor(tone.fg), 2.4)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(cx, cy), QPointF(
            cx + 132 * math.sin(needle), cy - 132 * math.cos(needle)))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(tone.fg))
        painter.drawEllipse(QPointF(cx, cy), 6, 6)
        painter.setBrush(QColor(tone.bg))
        painter.drawEllipse(QPointF(cx, cy), 2.2, 2.2)

        painter.setPen(QColor(tone.fg3))
        painter.setFont(font(8, 400, True))
        labels = [0.0, 0.25, 0.5, 0.75, 1.0]
        positions = ((25, 247), (85, 92), (230, 31), (375, 92), (435, 247))
        for ratio, (x, y) in zip(labels, positions):
            value = self._max * ratio
            text = f"{value:.0f}" if value >= 10 else f"{value:.1f}"
            painter.drawText(QRectF(x - 26, y - 10, 52, 12),
                             Qt.AlignCenter, text)
        painter.end()


class SpeedPageMixin:
    """网速测试页：延迟 / 上下行测速、实时读数与取消。"""

    def _create_speed_page(self):
        """创建测速页面（设计稿 screen-04）"""
        page = QWidget()
        self.speed_page = page
        layout = vbox(14, (0, 0, 0, 0), page)

        self.speed_seg = Segmented(["下载", "上传", "延迟"], 0)
        self.speed_seg.currentChanged.connect(self._on_speed_mode_changed)

        self.speed_cancel_btn = ghost_button("取消")
        self.speed_cancel_btn.clicked.connect(self._cancel_speed_test)
        self.speed_cancel_btn.hide()

        self.speed_btn = primary_button("开始测速", None)
        self.speed_btn.clicked.connect(self._start_speed_test)

        self.speed_head = page_head(
            "SPEED TEST / LIVE",
            "此刻，你的网络有多快。",
            self._speed_desc(),
            [self.speed_seg, self.speed_cancel_btn, self.speed_btn])
        layout.addWidget(self.speed_head)

        body = ResponsiveColumns(left_stretch=16, right_stretch=10)
        layout.addWidget(body, 1)

        # ---------------- 左：大仪表 ----------------
        self.speed_gauge_card = Card(16, 0)
        head = hbox(12, (0, 0, 0, 0))
        self.speed_title_label = lbl("下载速度", 11, theme.TEXT_MAIN, 600)
        head.addWidget(self.speed_title_label)
        head.addStretch()
        self.speed_state_pill = Pill("待测试", "dim", None)
        head.addWidget(self.speed_state_pill)
        self.speed_engine_pill = Pill("引擎：内置", "dim", None, small=True)
        head.addWidget(self.speed_engine_pill)
        self.speed_gauge_card.body.addLayout(head)
        self.speed_gauge_card.body.addSpacing(14)

        self.speed_gauge = _SpeedGauge()
        self.speed_gauge_card.body.addWidget(self.speed_gauge, 1)

        self.speed_chart = create_chart()
        self.speed_chart.setFixedHeight(64)
        self.speed_chart.hide()
        self.speed_gauge_card.body.addWidget(self.speed_chart)

        self.speed_gauge_card.body.addSpacing(8)
        self.speed_gauge_card.body.addWidget(hline())

        foot = hbox(10, (0, 13, 0, 0))
        self.speed_foot_label = lbl("耗时 -- · 已用流量 --", 10,
                                    theme.TEXT_3)
        foot_meta = hbox(8, (0, 0, 0, 0))
        foot_meta.addWidget(ic("clock", 13, theme.TEXT_3))
        foot_meta.addWidget(self.speed_foot_label)
        self.net_dn_label = mono("↓ 0 B/s", 10, theme.TEXT_3)
        self.net_up_label = mono("↑ 0 B/s", 10, theme.TEXT_3)
        self.net_dn_label.hide()
        self.net_up_label.hide()
        foot_meta.addWidget(self.net_dn_label)
        foot_meta.addWidget(self.net_up_label)
        foot.addLayout(foot_meta)
        foot.addStretch()
        share = ghost_button("分享结果")
        share.clicked.connect(self._share_speed_result)
        self.speed_share_btn = share
        self.speed_report_btn = primary_button("保存报告", None)
        self.speed_report_btn.clicked.connect(self._save_speed_report)
        foot.addWidget(share)
        foot.addWidget(self.speed_report_btn)
        self.speed_gauge_card.body.addLayout(foot)

        self.speed_status_label = lbl("", 10, theme.TEXT_3)
        self.speed_status_label.hide()
        self.speed_gauge_card.body.addWidget(self.speed_status_label)

        # 任务进度统一由内容区顶部彗星条呈现
        body.add_left(self.speed_gauge_card, 16)

        # ---------------- 右：结果 / 质量 / 历史 ----------------
        right = body.right

        result_card = Card(16, 0, tone=theme.INK)
        result_head = QWidget()
        head_row = hbox(10, (0, 0, 0, 0), result_head)
        head_row.addWidget(lbl("本次结果", 11, theme.TEXT_MAIN, 600))
        head_row.addStretch()
        node_btn = ghost_button("更换节点")
        node_btn.clicked.connect(self._show_node_menu)
        head_row.addWidget(node_btn)
        result_card.body.addWidget(result_head)
        result_card.body.addSpacing(14)

        self.download_value = mono("--", 12, theme.TEXT_MAIN)
        self.upload_value = mono("--", 12, theme.TEXT_MAIN)
        self.ping_value = mono("--", 12, theme.TEXT_MAIN)
        for key, value_label, unit in (
                ("下载", self.download_value, "Mbps"),
                ("上传", self.upload_value, "Mbps"),
                ("延迟", self.ping_value, "ms")):
            result_card.body.addWidget(hline())
            result_card.body.addWidget(
                self._speed_result_row(key, value_label, unit))

        self.server_value = mono("自动选择", 9, theme.TEXT_2)
        self.server_value.setToolTip("测速完成后显示实际使用的节点")
        result_card.body.addWidget(hline())
        result_card.body.addWidget(self._speed_result_row("节点", self.server_value, ""))

        self.egress_value = mono("--", 9, theme.TEXT_2)
        self.egress_value.setMaximumWidth(210)
        result_card.body.addWidget(hline())
        result_card.body.addWidget(self._speed_result_row("出口", self.egress_value, ""))
        right.addWidget(result_card)

        quality_card = Card(16, 0)
        quality_card.body.addWidget(card_head("链路质量", "P95"))
        quality_card.body.addSpacing(14)
        quality_host = QWidget()
        self._quality_layout = vbox(0, (0, 0, 0, 0), quality_host)
        quality_card.body.addWidget(quality_host)
        right.addWidget(quality_card)
        self._speed_quality_grid = None
        self._refresh_speed_quality({}, {})

        history_card = Card(16, 0)
        history_card.body.addWidget(card_head("最近 7 次", "Mbps"))
        history_card.body.addSpacing(14)
        self.speed_hist_bars = Bars([], gap=7, radius=2)
        self.speed_hist_bars.setFixedHeight(54)
        history_card.body.addWidget(self.speed_hist_bars)
        self.speed_hist_hint = lbl("完成一次测速后，这里会显示历史趋势。",
                                   9, theme.TEXT_3)
        history_card.body.addWidget(self.speed_hist_hint)
        hist_foot = hbox(0, (0, 9, 0, 0))
        self.speed_hist_first = mono("--/--", 9, theme.TEXT_3)
        hist_foot.addWidget(self.speed_hist_first)
        hist_foot.addStretch()
        self.speed_hist_last_label = mono("最近", 9, theme.TEXT_3)
        hist_foot.addWidget(self.speed_hist_last_label)
        hist_foot.addStretch()
        self.speed_hist_best = mono("暂无记录", 9, theme.MINT)
        hist_foot.addWidget(self.speed_hist_best)
        history_card.body.addLayout(hist_foot)
        right.addWidget(history_card, 1)

        self._speed_mode = 0
        self._speed_results = {}
        self._live_style_dl = False
        self._live_style_up = False
        self._chart_dl = deque(maxlen=48)
        self._chart_up = deque(maxlen=48)
        self._chart_scale = 100.0
        self._gauge_scale = {"download": 1000.0, "upload": 1000.0}
        self._refresh_speed_history()
        self._refresh_speed_readout()
        self._restore_last_speed_result()

    # ---------------------------------------------------------------- 组件
    @staticmethod
    def _speed_result_row(key, value_label, unit):
        row = QWidget()
        line = hbox(8, (0, 7, 0, 7), row)
        line.addWidget(lbl(key, 10, theme.TEXT_3))
        line.addStretch()
        line.addWidget(value_label)
        if unit:
            line.addWidget(lbl(unit, 9, theme.TEXT_3))
        return row

    @staticmethod
    def _style_value(label, color):
        _recolor(label, color)

    def _speed_desc(self):
        return f"自动选择最近节点 · 智能时长 · {datetime.now():%H:%M} 更新"

    @staticmethod
    def _server_text(server):
        server = server or {}
        name = server.get("name") or "自动选择"
        latency = server.get("latency_ms")
        if isinstance(latency, (int, float)) and latency > 0:
            return f"{name} · {latency:.0f}ms"
        return str(name)

    @staticmethod
    def _egress_text(server):
        server = server or {}
        parts = [str(server.get(key) or "") for key in ("ip", "isp", "colo")]
        text = " · ".join(part for part in parts if part) or "--"
        if len(text) > 30:
            text = text[:29] + "…"
        return text

    def _apply_server_info(self, server):
        server = server or {}
        self.server_value.setText(self._server_text(server))
        self.egress_value.setText(self._egress_text(server))
        full = " · ".join(str(server.get(key) or "") for key in
                          ("ip", "isp", "colo") if server.get(key))
        self.egress_value.setToolTip(full or "未读取到出口信息")

    def _show_node_menu(self):
        """节点菜单：自动选择 / 自定义地址 / 当前节点信息。"""
        menu = QMenu(self)
        auto = QAction("自动选择（推荐）", menu)
        auto.triggered.connect(lambda: self._set_server_mode("auto"))
        menu.addAction(auto)
        custom = QAction("使用自定义节点…", menu)
        custom.triggered.connect(self._open_speed_settings)
        menu.addAction(custom)
        menu.addSeparator()
        server = (self._speed_results or {}).get("server") or {}
        current = QAction(
            ("当前：" + self._server_text(server))
            if server.get("name") else "尚未测速", menu)
        current.setEnabled(False)
        menu.addAction(current)
        menu.exec(QCursor.pos())

    def _set_server_mode(self, mode):
        if self.settings.update({"speed_server_mode": mode}):
            self._set_status(
                "已切换为自动选择测速节点" if mode == "auto"
                else "已切换为自定义节点，请在设置中填写地址", "ok")
        else:
            self._set_status("保存测速节点设置失败", "error")

    def _open_speed_settings(self):
        self._switch_page("settings")

    # ---------------------------------------------------------------- 数据
    def _previous_download(self):
        """上一次（不含本次）下载速度；没有返回 None。"""
        try:
            records = self.cache.get_history("speed") or []
        except Exception:
            records = []
        for record in reversed(records):
            download = (record.get("result") or {}).get("download") or {}
            value = download.get("speed_mbps")
            if isinstance(value, (int, float)):
                return float(value)
        return None

    def _compare_text(self, value):
        previous = self._previous_download()
        if previous is None or previous <= 0:
            return "本次测速完成"
        diff = (value - previous) / previous * 100
        if abs(diff) < 3:
            return "与上次基本持平"
        return f"比上次{'快' if diff > 0 else '慢'} {abs(diff):.0f}%"

    def _refresh_speed_quality(self, ping, results=None):
        ping = ping or {}
        results = results if isinstance(results, dict) else (self._speed_results or {})

        def value_of(source, key, fmt):
            value = (source or {}).get(key)
            return fmt.format(value) if isinstance(value, (int, float)) else "--"

        loss = ping.get("loss_rate")
        loaded = results.get("loaded_latency") or {}
        bufferbloat = results.get("bufferbloat") or {}
        added = bufferbloat.get("added_ms")
        grade = bufferbloat.get("grade") or "--"
        if grade == "unknown":
            grade = "--"
        added_text = f"{float(added):.0f}" if isinstance(added, (int, float)) else "--"
        loaded_ms = loaded.get("down_p95") or loaded.get("up_p95")
        loaded_text = (f"{float(loaded_ms):.0f}"
                       if isinstance(loaded_ms, (int, float)) else "--")
        items = (
            ("P50 延迟", value_of(ping, "p50", "{:.0f}"), "ms", theme.TEXT_MAIN),
            ("P95 延迟", value_of(ping, "p95", "{:.0f}"), "ms", theme.TEXT_MAIN),
            ("抖动", value_of(ping, "jitter_ms", "{:.1f}"), "ms", theme.TEXT_MAIN),
            ("丢包", value_of(ping, "loss_rate", "{:.1f}"), "%",
             theme.TEXT_MAIN if not loss else theme.WARNING),
            ("满载延迟", loaded_text, "ms", theme.TEXT_MAIN),
            ("缓冲膨胀", grade, added_text + "ms" if added_text != "--" else "",
             theme.TEXT_MAIN),
        )
        old = self._speed_quality_grid
        if old is not None:
            self._quality_layout.removeWidget(old)
            old.hide()
            old.setParent(None)
            old.deleteLater()
        grid = MiniGrid(items, 3)
        self._quality_layout.addWidget(grid)
        self._speed_quality_grid = grid

    def _refresh_speed_history(self):
        """最近 7 次测速：真实记录按 600 Mbps 满刻度换算柱高。"""
        try:
            records = self.cache.get_history("speed") or []
        except Exception:
            records = []
        speeds, dates = [], []
        for record in records[-7:]:
            result = record.get("result") or {}
            download = result.get("download") or {}
            speed = download.get("speed_mbps")
            if isinstance(speed, (int, float)):
                speeds.append(float(speed))
                stamp = str(record.get("timestamp", ""))
                dates.append(stamp[5:10].replace("-", "/") or "--/--")

        if speeds:
            best = max(speeds)
            scale = max(100.0, math.ceil(best / 100.0) * 100.0)
            values = []
            for index, speed in enumerate(speeds):
                if speed == best:
                    style = "best"
                elif index == len(speeds) - 1:
                    style = "cur"
                else:
                    style = ""
                values.append((min(1.0, speed / scale), style))
            first = dates[0] if dates else "--/--"
            last = dates[-1] if dates else "最近"
            best_text = f"最高 {best:.0f}"
            self.speed_hist_hint.hide()
        else:
            values = []
            first = "--/--"
            last = "最近"
            best_text = "暂无记录"
            self.speed_hist_hint.show()

        self.speed_hist_bars.set_values(values)
        self.speed_hist_first.setText(first)
        self.speed_hist_last_label.setText(last)
        self.speed_hist_best.setText(best_text)

    @staticmethod
    def _nice_scale(value):
        """把表盘满刻度收敛到 100/250/500/1000… 的常用档位。"""
        try:
            value = float(value)
        except (TypeError, ValueError):
            return 1000.0
        for scale in (100, 250, 500, 1000, 2500, 5000, 10000):
            if value <= scale * 0.85:
                return float(scale)
        return 10000.0

    def _refresh_speed_readout(self):
        """把当前模式的真实结果写进仪表读数、单位和状态胶囊。"""
        mode = self._speed_mode
        results = self._speed_results or {}
        titles = ("下载速度", "上传速度", "网络延迟")
        units = ("MBPS · DOWNLOAD", "MBPS · UPLOAD", "MS · LATENCY")
        self.speed_title_label.setText(titles[mode])
        self.speed_gauge.unit_label.setText(units[mode])

        value, max_value, pill_text = None, 1000.0, "等待测速"
        if mode == 0:
            data = results.get("download") or {}
            max_value = self._gauge_scale.get("download", 1000.0)
            if data.get("success"):
                value = float(data.get("speed_mbps") or 0)
                max_value = self._gauge_scale["download"] = self._nice_scale(
                    max(value * 1.15, 1.0))
                pill_text = self._compare_text(value)
            elif data:
                pill_text = "下载测速未完成"
        elif mode == 1:
            data = results.get("upload") or {}
            max_value = self._gauge_scale.get("upload", 1000.0)
            if data.get("success"):
                value = float(data.get("speed_mbps") or 0)
                max_value = self._gauge_scale["upload"] = self._nice_scale(
                    max(value * 1.15, 1.0))
                pill_text = "本次上传测速完成"
            elif data:
                pill_text = "上传测速未完成"
        else:
            data = results.get("ping") or {}
            max_value = 200.0
            if data.get("success"):
                value = float(data.get("avg_latency") or 0)
                max_value = (200.0 if value <= 170 else
                             500.0 if value <= 450 else 1000.0)
                pill_text = "本次延迟测试完成"
            elif data:
                pill_text = "延迟测试未完成"

        self.speed_gauge.value_label.setText(
            f"{value:.1f}" if value is not None else "0.0")
        self.speed_gauge.set_value(value or 0.0, max_value)
        self.speed_gauge.pill.setText(pill_text)
        self.speed_gauge.pill.set_tone("ok" if value is not None else "dim")

    def _restore_last_speed_result(self):
        """启动/切页时恢复上一次真实测速结果，而不是空白等新测试。"""
        try:
            data = self.state.get_latest("speed")
        except Exception:
            data = None
        if not isinstance(data, dict) or not data:
            return
        download = data.get("download") or {}
        upload = data.get("upload") or {}
        ping = data.get("ping") or {}
        if not download.get("success") and not ping.get("success"):
            return

        self._speed_results = data
        if ping.get("success"):
            self.ping_value.setText(str(ping.get("avg_latency")))
        else:
            self.ping_value.setText("--")
        if download.get("success"):
            self.download_value.setText(str(download.get("speed_mbps")))
        else:
            self.download_value.setText("--")
        if upload.get("success"):
            self.upload_value.setText(str(upload.get("speed_mbps")))
        else:
            self.upload_value.setText("--")
        self._refresh_speed_quality(ping, data)
        self._apply_server_info(data.get("server"))
        self._refresh_speed_readout()
        self.speed_state_pill.setText("上次结果")
        self.speed_state_pill.set_tone("dim")
        self.speed_btn.setText("重新测试")
        self.speed_foot_label.setText("显示上次测速结果，点击「重新测试」更新")

    def _on_speed_mode_changed(self, index):
        self._speed_mode = index
        self._refresh_speed_readout()

    def _share_speed_result(self):
        results = self._speed_results or {}
        download = results.get("download") or {}
        upload = results.get("upload") or {}
        ping = results.get("ping") or {}
        if not download.get("success"):
            self._set_status("暂无测速结果可分享")
            self._notify("请先完成一次测速", "warn")
            return
        lines = ["网络优化助手 · 测速结果",
                 f"下载：{download.get('speed_mbps', '--')} Mbps"]
        if upload.get("success"):
            lines.append(f"上传：{upload.get('speed_mbps', '--')} Mbps")
        if ping.get("success"):
            lines.append(f"延迟：{ping.get('avg_latency', '--')} ms"
                         f"（P95 {ping.get('p95', '--')} ms · "
                         f"抖动 {ping.get('jitter_ms', '--')} ms）")
        server = results.get("server") or {}
        if server.get("name"):
            lines.append(f"节点：{self._server_text(server)}")
        egress = self._egress_text(server)
        if egress != "--":
            lines.append(f"出口：{egress}")
        bufferbloat = results.get("bufferbloat") or {}
        if bufferbloat.get("grade") not in (None, "", "unknown"):
            lines.append(
                f"缓冲膨胀：{bufferbloat.get('grade')}"
                f"（满载 +{bufferbloat.get('added_ms', '--')} ms）")
        lines.append(f"时间：{datetime.now():%Y-%m-%d %H:%M}")
        text = "\n".join(lines)
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(text)
            self.speed_share_btn.setText("已复制")
            self._notify("测速结果已复制，可直接粘贴分享", "ok")
            QTimer.singleShot(2000,
                              lambda: self.speed_share_btn.setText("分享结果"))
        except Exception:
            self._set_status("复制测速结果失败")
            self._notify("复制测速结果失败", "error")

    def _save_speed_report(self):
        """把本次测速结果导出为报告文件。"""
        results = self._speed_results or {}
        download = results.get("download") or {}
        if not download.get("success"):
            self._set_status("暂无测速结果可保存")
            self._notify("请先完成一次测速", "warn")
            return
        from core.report import ReportDoc, ReportSection
        ping = results.get("ping") or {}
        upload = results.get("upload") or {}
        bufferbloat = results.get("bufferbloat") or {}
        loaded = results.get("loaded_latency") or {}
        stability = results.get("stability") or {}
        server = results.get("server") or {}
        sections = [
            ReportSection("下载", [f"{download.get('speed_mbps', '--')} Mbps"]),
            ReportSection("上传", [f"{upload.get('speed_mbps', '--')} Mbps"]),
            ReportSection("延迟", [
                f"平均 {ping.get('avg_latency', '--')} ms · "
                f"P95 {ping.get('p95', '--')} ms · "
                f"抖动 {ping.get('jitter_ms', '--')} ms · "
                f"丢包 {ping.get('loss_rate', '--')}%"]),
        ]
        if server.get("name"):
            sections.append(ReportSection("测速节点", [
                self._server_text(server),
                f"出口 {self._egress_text(server)}",
            ]))
        if bufferbloat.get("grade") not in (None, "", "unknown"):
            sections.append(ReportSection("链路质量", [
                f"缓冲膨胀 {bufferbloat.get('grade')} · "
                f"满载附加延迟 {bufferbloat.get('added_ms', '--')} ms"
                f"（空闲 P50 {loaded.get('idle_p50', '--')} ms）",
                f"稳定性 {stability.get('cv', '--')} CV"
                f"（{stability.get('grade', '--')}）",
            ]))
        doc = ReportDoc(
            kind="speed",
            title="网速测试报告",
            summary=(f"下载 {download.get('speed_mbps', '--')} Mbps · "
                     f"上传 {upload.get('speed_mbps', '--')} Mbps"),
            sections=sections,
            meta={"版本": __version__},
        )
        if self._export_report_dialog(doc):
            self.speed_report_btn.setText("已保存")
            self._notify("测速报告已保存", "ok")
            QTimer.singleShot(
                2000, lambda: self.speed_report_btn.setText("保存报告"))

    @staticmethod
    def _fmt_traffic(kilobytes):
        megabytes = max(0.0, float(kilobytes or 0)) / 1024.0
        if megabytes >= 1024:
            return f"{megabytes / 1024:.1f} GB"
        return f"{megabytes:.1f} MB"

    # ---------------------------------------------------------------- 测速流程
    def _start_speed_test(self):
        """开始测速"""
        if worker_running(getattr(self, "_speed_worker", None)):
            self._set_status("测速正在进行中，请稍候", "warn")
            return
        self.logger.info("开始网速测试")
        self.speed_btn.setEnabled(False)
        self.speed_btn.setText("测速中...")
        self.speed_cancel_btn.setEnabled(True)
        self.speed_cancel_btn.show()
        self.speed_state_pill.setText("测速中")
        self.speed_state_pill.set_tone("warn")
        self.speed_engine_pill.setText("引擎：检测中")
        self.speed_engine_pill.set_tone("dim")
        self.speed_foot_label.setText("正在测速...")
        self.net_dn_label.show()
        self.net_up_label.show()

        self.speed_seg.set_current(0)
        self._speed_mode = 0
        self._speed_results = {}
        self.download_value.setText("--")
        self.upload_value.setText("--")
        self.ping_value.setText("--")
        for value_label in (self.download_value, self.upload_value,
                            self.ping_value):
            self._style_value(value_label, theme.TEXT_MAIN)
        self._refresh_speed_quality({}, {})
        self._refresh_speed_readout()

        self._set_status("正在进行网速测试...")
        self._live_style_dl = False
        self._live_style_up = False
        self._chart_dl.clear()
        self._chart_up.clear()
        self._chart_scale = 100.0
        self._gauge_scale = {"download": 1000.0, "upload": 1000.0}
        self.speed_chart.set_series([], [])
        self.speed_chart.hide()
        self.server_value.setText("探测中…")
        self.egress_value.setText("--")

        worker = SpeedTestWorker()
        self._speed_worker = worker
        worker.engine.connect(self._on_speed_engine)
        worker.status.connect(self._on_speed_status)
        worker.live.connect(self._on_speed_live)
        worker.upline.connect(self._on_speed_uplive)
        worker.done.connect(self._on_speed_finished)
        self._start_worker(worker)

    def _cancel_speed_test(self):
        """用户主动取消测速：通知后台线程在下一个检查点退出。"""
        worker = getattr(self, "_speed_worker", None)
        if isinstance(worker, SpeedTestWorker) and worker_running(worker):
            worker.cancel()
            self.speed_cancel_btn.setEnabled(False)
            self.speed_btn.setText("正在取消...")
            self._set_status("正在取消测速...")

    def _on_speed_status(self, text):
        """测速状态更新"""
        self.speed_status_label.setText(text)
        self.speed_foot_label.setText(text)

    def _on_speed_engine(self, text):
        """显示本次测速实际使用的引擎（worker 在选择后发出）。"""
        pill = getattr(self, "speed_engine_pill", None)
        if pill is None:
            return
        pill.setText(text)
        pill.set_tone("dim" if "内置" in text else "ok")

    def _push_chart(self, value, upload=False):
        """把一次实时采样写进曲线；满刻度随峰值自动放大。"""
        series = self._chart_up if upload else self._chart_dl
        try:
            series.append(max(0.0, float(value)))
        except (TypeError, ValueError):
            return
        peak = max(max(self._chart_dl, default=0.0),
                   max(self._chart_up, default=0.0), 1.0)
        if peak > self._chart_scale * 0.85:
            self._chart_scale = self._nice_scale(peak * 1.1)
        down = [min(1.0, item / self._chart_scale) for item in self._chart_dl]
        up = [min(1.0, item / self._chart_scale) for item in self._chart_up]
        self.speed_chart.set_series(down, up)
        self.speed_chart.show()

    def _bump_gauge_scale(self, mode, value):
        scale = self._gauge_scale.get(mode, 1000.0)
        if value > scale * 0.8:
            scale = self._gauge_scale[mode] = self._nice_scale(value * 1.15)
        return scale

    def _on_speed_live(self, mbps):
        """实时显示当前瞬时下载速度"""
        self.download_value.setText(f"{mbps:.1f}")
        if not self._live_style_dl:
            self._live_style_dl = True
            self._style_value(self.download_value, theme.MINT)
        self._push_chart(mbps, upload=False)
        if self._speed_mode == 0:
            self.speed_gauge.value_label.setText(f"{mbps:.1f}")
            self.speed_gauge.set_value(
                mbps, self._bump_gauge_scale("download", mbps))
            self.speed_gauge.pill.setText("实时采样中")

    def _on_speed_uplive(self, mbps):
        """实时显示当前瞬时上传速度"""
        self.upload_value.setText(f"{mbps:.1f}")
        if not self._live_style_up:
            self._live_style_up = True
            self._style_value(self.upload_value, theme.MINT)
        self._push_chart(mbps, upload=True)
        if self._speed_mode == 1:
            self.speed_gauge.value_label.setText(f"{mbps:.1f}")
            self.speed_gauge.set_value(
                mbps, self._bump_gauge_scale("upload", mbps))
            self.speed_gauge.pill.setText("实时上传采样中")

    def _fmt_rate(self, bps):
        """把字节/秒格式化为易读字符串"""
        if bps is None:
            return "--"
        if bps < 0:
            bps = 0.0
        if bps >= 1024 * 1024:
            return f"{bps / (1024 * 1024):.1f} MB/s"
        if bps >= 1024:
            return f"{bps / 1024:.0f} KB/s"
        return f"{bps:.0f} B/s"

    def _apply_net_rates(self, up, dn):
        """接收后台采样线程的速率并刷新底部实时网速（psutil 缺失时给一次性提示）"""
        if not self.traffic.enabled:
            if not getattr(self, "_psutil_warned", False):
                self._psutil_warned = True
                self._set_status("实时网速暂不可用（缺少 psutil 组件），其余功能正常")
            return
        up_l = getattr(self, "net_up_label", None)
        dn_l = getattr(self, "net_dn_label", None)
        if up_l is not None:
            up_l.setText(self._fmt_rate(up))
        if dn_l is not None:
            dn_l.setText(self._fmt_rate(dn))
        bup = getattr(self, "bottom_up_label", None)
        bdn = getattr(self, "bottom_down_label", None)
        if bup is not None:
            bup.setText("↑ " + self._fmt_rate(up))
        if bdn is not None:
            bdn.setText("↓ " + self._fmt_rate(dn))
        side_dn = getattr(self, "side_down_label", None)
        side_up = getattr(self, "side_up_label", None)
        dn_text = self._fmt_rate(dn)
        up_text = self._fmt_rate(up)
        if side_dn is not None:
            side_dn.setText(dn_text)
        if side_up is not None:
            side_up.setText(up_text)
        self._last_down_text = dn_text
        self._last_up_text = up_text
        try:
            self.state.push_traffic(up, dn)
        except Exception:
            pass
        self._refresh_home_metrics()

    def _on_speed_finished(self, results):
        """测速完成（结果为空表示任务失败或被取消）"""
        self.speed_btn.setEnabled(True)
        self.speed_btn.setText("重新测试")
        self.speed_cancel_btn.hide()
        self.speed_status_label.hide()
        self.net_dn_label.hide()
        self.net_up_label.hide()

        worker = getattr(self, "_speed_worker", None)
        cancelled = bool(getattr(worker, "was_cancelled", False))
        error = str(getattr(worker, "error_message", "") or "")
        self._speed_worker = None

        self._speed_results = results or {}
        if cancelled or not results:
            if cancelled:
                self.speed_state_pill.setText("已取消")
                self.speed_state_pill.set_tone("warn")
                self.speed_foot_label.setText("测速已取消")
                self._set_status("测速已取消", "warn")
            else:
                message = f"测速失败：{error or '未知错误'}"
                self.speed_state_pill.setText("测速失败")
                self.speed_state_pill.set_tone("error")
                self.speed_foot_label.setText(message)
                self._set_status(message, "error", 6000)
                self._notify(message, "error")
            for value_label in (self.download_value, self.upload_value,
                                self.ping_value):
                value_label.setText("--")
                self._style_value(value_label, theme.TEXT_MAIN)
            self._refresh_speed_quality({}, {})
            self._apply_server_info({})
            self._refresh_speed_readout()
            return

        if results.get("cancelled"):
            self.speed_state_pill.setText("已取消")
            self.speed_state_pill.set_tone("warn")
            for value_label in (self.download_value, self.upload_value,
                                self.ping_value):
                value_label.setText("--")
                self._style_value(value_label, theme.TEXT_MAIN)
            self._refresh_speed_quality({}, {})
            self._apply_server_info({})
            self.speed_foot_label.setText("测速已取消")
            self._refresh_speed_readout()
            self._set_status("测速已取消", "warn")
            self.logger.info("网速测试已取消")
            return

        # 延迟
        ping_result = results.get("ping", {})
        if ping_result.get("success"):
            latency = ping_result["avg_latency"]
            self.ping_value.setText(str(latency))
            self._style_value(self.ping_value, theme.TEXT_MAIN)
        else:
            self.ping_value.setText("失败")
            self._style_value(self.ping_value, theme.ERROR)

        # 下载
        download_result = results.get("download", {})
        if download_result.get("success"):
            speed = download_result["speed_mbps"]
            self.download_value.setText(str(speed))
            self._style_value(self.download_value, theme.TEXT_MAIN)
        else:
            self.download_value.setText("失败")
            self._style_value(self.download_value, theme.ERROR)

        # 上传
        upload_result = results.get("upload", {})
        if upload_result.get("success"):
            up_speed = upload_result["speed_mbps"]
            self.upload_value.setText(str(up_speed))
            self._style_value(self.upload_value, theme.TEXT_MAIN)
        else:
            self.upload_value.setText("不可测")
            self._style_value(self.upload_value, theme.WARNING)

        self._refresh_speed_quality(ping_result, results)
        self._apply_server_info(results.get("server"))
        self._refresh_speed_readout()

        duration = download_result.get("duration_s")
        total_kb = results.get("traffic_bytes")
        if isinstance(total_kb, (int, float)) and total_kb:
            total_kb = total_kb / 1024.0
        traffic = total_kb or download_result.get("downloaded_kb")
        parts = []
        if duration is not None:
            parts.append(f"耗时 {float(duration):.1f} s")
        if traffic is not None:
            parts.append(f"已用流量 {self._fmt_traffic(traffic)}")
        jitter = ping_result.get("jitter_ms")
        if isinstance(jitter, (int, float)):
            parts.append(f"抖动 {jitter:.1f} ms")
        bufferbloat = results.get("bufferbloat") or {}
        grade = bufferbloat.get("grade")
        if grade not in (None, "", "unknown"):
            parts.append(f"缓冲膨胀 {grade}")
        self.speed_foot_label.setText(
            " · ".join(parts) or "耗时 -- · 已用流量 --")

        self.speed_state_pill.setText("测试完成")
        self.speed_state_pill.set_tone("ok")
        self._set_status("测速完成", "ok")
        try:
            self._notify("测速完成", "ok")
        except Exception:
            pass
        # AppState.publish 内部已处理写盘失败并发出 save_failed 信号，
        # 这里不再做二次兜底，避免重复写盘与静默吞错。
        self.state.publish("speed", results)
        self._refresh_speed_history()
