"""设计稿组件库：把 ui-samples.html 的卡片、胶囊、环形分数、仪表与图表
映射成 PySide6 控件，页面只负责按设计稿的结构摆放。

所有颜色 / 字号 / 间距都取自 core.theme 的黑白双调令牌：Card 默认是
纸白卡（PAPER），传 ``tone=theme.INK`` 得到黑卡；放进卡片的控件按所在
表面自动换算颜色——页面仍然只写语义色（theme.TEXT_3、theme.MINT…），
同一份代码在黑面 / 白面上都成立。
"""

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath,
    QPalette, QPen,
)
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout,
    QListView, QPushButton, QSizePolicy, QStyle, QStyleOptionComboBox,
    QStylePainter, QVBoxLayout, QWidget,
)

import core.theme as theme
from ui import icons

SANS = theme.FONT_SANS
MONO = theme.FONT_MONO

_TONE_EVENTS = (QEvent.ParentChange, QEvent.Show, QEvent.Polish)


class _ToneWatcher(QObject):
    """表面观察者：盯住宿主控件的挂载 / 显示 / 抛光事件。

    独立的 QObject 子类保证 ``eventFilter`` 虚函数能被 PySide 解析到
    （挂在控件自身或普通 mixin 上都会被 QObject 的默认实现遮蔽）。
    """

    def __init__(self, host):
        super().__init__(host)
        self._host = host

    def eventFilter(self, obj, event):
        # 宿主析构期间 Python 属性可能已被清理，这里做防御式读取
        host = getattr(self, "_host", None)
        if host is not None and obj is host and event.type() in _TONE_EVENTS:
            host._sync_tone()
        return False


class _Toned:
    """按所在表面自动换色的混入：表面变化时用保存的规格重建样式。"""

    def _toned_init(self):
        self._applied_tone = None
        self.installEventFilter(_ToneWatcher(self))

    def _sync_tone(self):
        tone = theme.tone_of(self)
        if tone == self._applied_tone:
            return
        self._applied_tone = tone
        self._apply_tone(tone)

    def _apply_tone(self, tone):
        raise NotImplementedError


# ---------------------------------------------------------------- 字体与文本
def font(size=12, weight=400, mono=False, ls=0.0, italic=False):
    f = QFont(MONO if mono else SANS)
    f.setPixelSize(theme.text_size(size))
    f.setWeight(QFont.Weight(weight))
    f.setItalic(italic)
    if ls:
        f.setLetterSpacing(QFont.AbsoluteSpacing, ls)
    return f


def apply_font(widget, size=12, weight=400, mono=False, ls=0.0):
    widget.setFont(font(size, weight, mono, ls))
    return widget


class _Label(QLabel, _Toned):
    """带语义色的标签：颜色在落到表面时按黑 / 白换算。"""

    def __init__(self, text, size, color, weight, mono, ls, wrap, align):
        super().__init__(text)
        apply_font(self, size, weight, mono, ls)
        self._color_key = color
        if wrap:
            self.setWordWrap(True)
        if align is not None:
            self.setAlignment(align)
        self._toned_init()
        self._sync_tone()

    def _apply_tone(self, tone):
        color = theme.resolve(self._color_key, tone)
        self.setStyleSheet(f"color: {color}; background: transparent;")


def lbl(text="", size=12, color=theme.TEXT_MAIN, weight=400, mono=False,
        ls=0.0, wrap=False, align=None):
    label = _Label(text, size, color, weight, mono, ls, wrap, align)
    return label


def mono(text="", size=9, color=theme.TEXT_2, ls=0.0):
    return lbl(text, size, color, 400, True, ls)


def eyebrow(text, size=8, color=theme.TEXT_3):
    """全大写、字距很大的等宽小标签。"""
    return lbl(text, size, color, 500, True, size * 0.22)


def label_caps(text, color=theme.TEXT_4):
    return eyebrow(text, 8, color)


def dot(style="", size=5):
    return Dot(style, size)


# ---------------------------------------------------------------- 布局工具
def hbox(spacing=0, margins=(0, 0, 0, 0), parent=None):
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


def vbox(spacing=0, margins=(0, 0, 0, 0), parent=None):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


class _Hairline(QFrame, _Toned):
    def __init__(self, color, vertical):
        super().__init__()
        self._color_key = color
        if vertical:
            self.setFixedWidth(1)
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        else:
            self.setFixedHeight(1)
        self._toned_init()
        self._sync_tone()

    def _apply_tone(self, tone):
        color = theme.resolve(self._color_key, tone)
        self.setStyleSheet(
            f"background-color: {color}; border: none;")


def hline(color=theme.LINE):
    return _Hairline(color, vertical=False)


def vline(color=theme.LINE):
    return _Hairline(color, vertical=True)


# ---------------------------------------------------------------- 卡片
def _card_control_qss(tone):
    """卡片内标准控件（输入框 / 下拉 / 复选）的配套配色。

    输入框与下拉是「卡内凹槽」而不是浮在上面的白块：底色取卡面下沉一档的
    ``inset``，描边用发丝色，控件和卡片处在同一层，不会在文字周围留下
    一块明显更亮的方框。
    """
    t = theme.TONES[tone]
    return (
        f"QFrame#kitCard QLineEdit {{ background-color: {t.inset};"
        f" color: {t.fg}; border: 1px solid {t.line_strong};"
        " border-radius: 8px; padding: 8px 12px;"
        f" font-size: {theme.text_size(11)}px;"
        f" selection-background-color: {t.on_bg};"
        f" selection-color: {t.on_fg}; }}"
        f"QFrame#kitCard QLineEdit:focus {{ border: 1px solid {t.focus}; }}"
        f"QFrame#kitCard QComboBox {{ background-color: {t.inset};"
        f" color: {t.fg}; border: 1px solid {t.line_strong};"
        " border-radius: 8px; padding: 6px 28px 6px 10px;"
        f" font-size: {theme.text_size(11)}px; }}"
        f"QFrame#kitCard QComboBox:hover {{ border-color: {t.mid}; }}"
        f"QFrame#kitCard QComboBox:focus {{ border: 1px solid {t.focus}; }}"
        "QFrame#kitCard QComboBox::drop-down { border: none; width: 22px; }"
        # 弹出列表是独立窗口，选择器不一定能命中；这里仍补一份带
        # 文字色的完整配色，避免继承卡片的深色文字落到深色弹层上。
        f"QFrame#kitCard QComboBox QAbstractItemView {{"
        f" background-color: {t.raised}; color: {t.fg};"
        f" border: 1px solid {t.line_strong}; border-radius: 8px;"
        " padding: 4px; outline: 0;"
        f" selection-background-color: {t.sel_bg};"
        f" selection-color: {t.fg}; }}"
        f"QFrame#kitCard QComboBox QAbstractItemView::item {{"
        f" min-height: 24px; padding: 0 8px; border-radius: 6px;"
        f" color: {t.fg}; }}"
        f"QFrame#kitCard QCheckBox {{ color: {t.fg};"
        f" font-size: {theme.text_size(11)}px; spacing: 8px; }}"
        "QFrame#kitCard QCheckBox::indicator { width: 18px; height: 18px;"
        f" border: 1px solid {t.line_strong}; border-radius: 4px;"
        f" background-color: {t.inset}; }}"
        "QFrame#kitCard QCheckBox::indicator:checked {"
        f" background-color: {t.ok}; border-color: {t.ok}; }}"
    )


class Card(QFrame, _Toned):
    """表面卡：默认纸白，``tone=theme.INK`` 为黑卡。

    CSS .card：大圆角、1px 发丝描边；卡内控件（文本框 / 下拉 / 复选）
    随表面一起换色，页面代码无需区分黑白。
    """

    def __init__(self, padding=None, spacing=0, radius=None, bg=None,
                 border=theme.LINE, parent=None, tone=theme.PAPER_TONE):
        super().__init__(parent)
        self.setObjectName("kitCard")
        padding = theme.CARD_PADDING if padding is None else padding
        radius = theme.CARD_RADIUS if radius is None else radius
        self._padding = padding
        self._spacing = spacing
        self._radius = radius
        self._bg = bg
        self._border = border
        theme.mark_tone(self, tone)
        self.body = vbox(spacing, (padding, padding, padding, padding), self)
        self._toned_init()
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        background = self._bg or t.bg
        border = theme.resolve(self._border, tone)
        if self._bg is None and self._border is theme.LINE:
            border = t.line_strong if tone == theme.PAPER_TONE else t.line
        self.setStyleSheet(
            f"QFrame#kitCard {{ background-color: {background};"
            f" border: 1px solid {border};"
            f" border-radius: {self._radius}px; }}"
            + _card_control_qss(tone))

    def add(self, widget, stretch=0, align=None):
        if align is None:
            self.body.addWidget(widget, stretch)
        else:
            self.body.addWidget(widget, stretch, align)
        return widget

    def add_layout(self, layout, stretch=0):
        self.body.addLayout(layout, stretch)
        return layout

    def head(self, title, note=""):
        """卡片头：11px 标题 + 右侧 8px 等宽说明。"""
        row = QWidget()
        layout = hbox(12, (0, 0, 0, 0), row)
        layout.addWidget(lbl(title, 11, theme.TEXT_MAIN, 600))
        layout.addStretch()
        if note:
            layout.addWidget(lbl(note, 8, theme.TEXT_4, 400, True, 0.8))
        self.body.addWidget(row)
        return row


# ---------------------------------------------------------------- 基础元件
class ComboBox(QComboBox, _Toned):
    """下拉选择：闭合态是卡内凹槽，弹出列表按所在表面单独配色。

    QComboBox 的弹出列表是独立的顶层窗口，应用级样式里的
    ``QComboBox QAbstractItemView`` 在部分平台上匹配不到，同时卡片里
    ``QComboBox { color }`` 的文字色会被弹层继承，出现「深底深字」。
    这里直接给弹出视图设置样式和调色板，任何表面下选项都清晰可读。
    """

    def __init__(self, items=(), parent=None):
        super().__init__(parent)
        self.addItems(list(items))
        self.setCursor(Qt.PointingHandCursor)
        view = QListView(self)
        view.setFrameShape(QFrame.NoFrame)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setView(view)
        self._view = view
        self._tone = theme.DEFAULT_TONE
        self._toned_init()
        self._sync_tone()

    # ------------------------------------------------------------ 表面
    def _apply_tone(self, tone):
        self._tone = tone
        t = theme.TONES[tone]
        self.setStyleSheet(
            f"QComboBox {{ background-color: {t.inset}; color: {t.fg};"
            f" border: 1px solid {t.line_strong}; border-radius: 8px;"
            " padding: 6px 24px 6px 10px;"
            f" font-size: {theme.text_size(11)}px; }}"
            f"QComboBox:hover {{ border-color: {t.mid}; }}"
            f"QComboBox:focus {{ border-color: {t.focus}; }}"
            "QComboBox::drop-down { border: none; width: 22px; }"
            "QComboBox::down-arrow { image: none; }")
        self._style_popup(t)
        self.update()

    def _style_popup(self, t):
        self._view.setStyleSheet(
            f"QAbstractItemView {{ background-color: {t.raised};"
            f" color: {t.fg}; border: 1px solid {t.line_strong};"
            " border-radius: 8px; padding: 4px; outline: 0;"
            f" selection-background-color: {t.sel_bg};"
            f" selection-color: {t.fg}; }}"
            f"QAbstractItemView::item {{ min-height: 24px;"
            f" padding: 0 8px; border-radius: 6px; color: {t.fg}; }}"
            f"QAbstractItemView::item:selected {{"
            f" background-color: {t.sel_bg}; color: {t.fg}; }}")
        palette = self._view.palette()
        palette.setColor(QPalette.Base, QColor(t.raised))
        palette.setColor(QPalette.Window, QColor(t.raised))
        palette.setColor(QPalette.Text, QColor(t.fg))
        palette.setColor(QPalette.WindowText, QColor(t.fg))
        palette.setColor(QPalette.AlternateBase, QColor(t.raised))
        palette.setColor(QPalette.Highlight, QColor(t.sel_bg))
        palette.setColor(QPalette.HighlightedText, QColor(t.fg))
        self._view.setPalette(palette)
        self._style_popup_container()

    def _style_popup_container(self):
        """弹层容器的底色与列表一致，避免圆角外露出系统黑角。"""
        t = theme.TONES[self._tone]
        container = self._view.parentWidget()
        if container is not None and container is not self:
            container.setObjectName("kitComboPopup")
            container.setStyleSheet(
                f"QFrame#kitComboPopup {{ background-color: {t.raised};"
                " border: none; }")

    def showPopup(self):
        self._sync_tone()
        super().showPopup()
        self._style_popup_container()

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)
        t = theme.TONES[self._tone]
        color = t.fg3 if self.isEnabled() else t.disabled_fg
        chevron = icons.pixmap("chevron", 12, color, 1.8)
        painter.drawPixmap(
            self.width() - 17, (self.height() - 12) // 2, chevron)
        painter.end()


class Dot(QWidget):
    def __init__(self, style="", size=5, parent=None):
        super().__init__(parent)
        self._style = style
        self._size = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        tone = theme.on(self)
        colors = {"ok": tone.ok, "warn": tone.warn, "error": tone.err}
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(colors.get(self._style, tone.fg3)))
        painter.drawEllipse(QRectF(0, 0, self._size, self._size))
        painter.end()

    def set_style(self, style):
        if style != self._style:
            self._style = style
            self.update()


class Pill(QFrame, _Toned):
    """CSS .pill：圆角胶囊，可选状态点；支持运行时切换 tone。"""

    def __init__(self, text="", tone="", dot_style=None, small=False,
                 icon_name=None, parent=None):
        super().__init__(parent)
        self.setObjectName("kitPill")
        self._semantic = tone
        self._dot = None
        self._icon = None
        self._small = small
        pad_x, pad_y = (7, 4) if small else (11, 6)
        layout = hbox(7, (pad_x, pad_y, pad_x, pad_y), self)
        if dot_style is not None:
            self._dot = Dot(dot_style)
            layout.addWidget(self._dot)
        if icon_name:
            self._icon = ic(icon_name, 11, theme.TEXT_2)
            layout.addWidget(self._icon)
        self._label = lbl(text, 10 if not small else 9, theme.TEXT_2, 400,
                          True, 0.8)
        layout.addWidget(self._label)
        self._toned_init()
        self._sync_tone()

    def _pill_palette(self, tone):
        t = theme.TONES[tone]
        return {
            "": (t.fg2, t.line, None),
            "ok": (t.ok, t.ok_line, t.ok_bg),
            "warn": (t.warn, t.warn_line, t.warn_bg),
            "error": (t.err, t.err_line, None),
            "dim": (t.fg3, t.line, None),
            "on": (t.fg, t.line_strong, None),
        }

    def _apply_tone(self, tone):
        self._restyle()

    def _restyle(self):
        tone = theme.tone_of(self)
        color, border, bg = self._pill_palette(tone).get(
            self._semantic, self._pill_palette(tone)[""])
        self.setStyleSheet(
            f"QFrame#kitPill {{ background-color: {bg or 'transparent'};"
            f" border: 1px solid {border}; border-radius: 9px; }}")
        self._label.setStyleSheet(
            f"color: {color}; background: transparent;")

    def set_tone(self, tone):
        """运行时更新颜色（文字会保留）。"""
        if tone == self._semantic:
            return
        self._semantic = tone
        self._restyle()
        if self._dot is not None:
            self._dot.set_style({"ok": "ok", "warn": "warn",
                                 "error": "error"}.get(tone, "dim"))

    def setText(self, text):
        self._label.setText(text)

    def text(self):
        return self._label.text()


class Switch(QWidget):
    """44×26 开关：开启为实心强调块，关闭为半透明槽。"""

    toggled = Signal(bool)

    def __init__(self, checked=True, parent=None):
        super().__init__(parent)
        self._checked = bool(checked)
        self.setFixedSize(44, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("开关")

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        checked = bool(checked)
        if checked != self._checked:
            self._checked = checked
            self.update()
            self.toggled.emit(checked)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.setChecked(not self._checked)
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.setChecked(not self._checked)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        if self._checked:
            painter.setBrush(QColor(tone.on_bg))
            knob = QColor(tone.inset if tone.key == theme.INK else tone.bg)
        else:
            painter.setBrush(QColor(tone.mid))
            knob = QColor(tone.fg3)
        painter.drawRoundedRect(QRectF(0, 0, 44, 26), 13, 13)
        painter.setBrush(knob)
        x = 21 if self._checked else 3
        painter.drawEllipse(QRectF(x, 3, 20, 20))
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(tone.focus), 1.5))
            painter.drawRoundedRect(QRectF(1, 1, 42, 24), 12, 12)
        painter.end()


class _SegLabel(QLabel):
    clicked = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class Segmented(QFrame, _Toned):
    """CSS .seg：分段选择器，选中段为实心强调块。"""

    currentChanged = Signal(int)

    def __init__(self, options, current=0, parent=None):
        super().__init__(parent)
        self.setObjectName("kitSegmented")
        self._labels = []
        self._current = current
        self._toned_init()
        layout = hbox(2, (2, 2, 2, 2), self)
        for index, text in enumerate(options):
            item = _SegLabel(text)
            item.setCursor(Qt.PointingHandCursor)
            item.setFocusPolicy(Qt.StrongFocus)
            item.setAccessibleName(text)
            item.setAlignment(Qt.AlignCenter)
            item.setFixedHeight(26)
            item.clicked.connect(lambda i=index: self.set_current(i, emit=True))
            layout.addWidget(item)
            self._labels.append(item)
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        self.setStyleSheet(
            "QFrame#kitSegmented { border: 1px solid " + t.line +
            "; border-radius: 8px; background: transparent; }")
        for index, item in enumerate(self._labels):
            active = index == self._current
            item.setStyleSheet(
                "QLabel { border-radius: 6px; padding: 0 10px;"
                f" font-size: {theme.text_size(9)}px;"
                f" font-weight: {600 if active else 400};"
                f" color: {t.on_fg if active else t.fg3};"
                f" background-color: {t.on_bg if active else 'transparent'}; }}"
                f"QLabel:focus {{ border: 1px solid {t.focus}; }}"
            )

    def set_current(self, index, emit=False, force=False):
        if (0 <= index < len(self._labels)
                and (index != self._current or force)):
            self._current = index
            self._apply_tone(theme.tone_of(self))
            if emit:
                self.currentChanged.emit(index)

    def current(self):
        return self._current


class IconButton(QFrame, _Toned):
    """32×32 发丝描边图标按钮。"""

    clicked = Signal()

    def __init__(self, icon_name, size=32, icon_size=14,
                 color=theme.TEXT_3, parent=None):
        super().__init__(parent)
        self.setObjectName("kitIconButton")
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(icon_name)
        self._icon_spec = (icon_name, icon_size, color)
        self._toned_init()
        layout = vbox(0, (0, 0, 0, 0), self)
        layout.setAlignment(Qt.AlignCenter)
        self._icon_label = ic(icon_name, icon_size, color)
        layout.addWidget(self._icon_label, 0, Qt.AlignCenter)
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        self.setStyleSheet(
            f"QFrame#kitIconButton {{ border: 1px solid {t.line};"
            " border-radius: 8px;"
            " background: transparent; }"
            f"QFrame#kitIconButton:hover {{ border-color: {t.mid}; }}")
        name, size, color = self._icon_spec
        self._icon_label.setPixmap(
            icons.pixmap(name, size, theme.resolve(color, tone), 1.6))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class Hint(QFrame, _Toned):
    """浅色提示条：图标 + 9px 说明。"""

    def __init__(self, text, icon_name="check", tone="mint", parent=None):
        super().__init__(parent)
        self.setObjectName("kitHint")
        self._mint = tone == "mint"
        self._icon_name = icon_name
        self._toned_init()
        layout = hbox(8, (10, 9, 10, 9), self)
        self._icon_label = ic(icon_name, 12, theme.MINT if self._mint
                              else theme.TEXT_3)
        layout.addWidget(self._icon_label)
        self._label = lbl(text, 9, theme.TEXT_2, 400, False, 0, wrap=True)
        layout.addWidget(self._label, 1)
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        bg = t.ok_bg if self._mint else "transparent"
        icon_color = t.ok if self._mint else t.fg3
        self.setStyleSheet(
            f"QFrame#kitHint {{ background-color: {bg};"
            f" border: 1px solid {t.line}; border-radius: 8px; }}")
        self._icon_label.setPixmap(
            icons.pixmap(self._icon_name, 12, icon_color, 1.6))

    def setText(self, text):
        self._label.setText(text)


class Avatar(QFrame, _Toned):
    def __init__(self, icon_name, size=32, color=theme.TEXT_2,
                 border=theme.LINE_STRONG, parent=None):
        super().__init__(parent)
        self.setObjectName("kitAvatar")
        self.setFixedSize(size, size)
        self._icon_name = icon_name
        self._size = size
        self._color_key = color
        self._border_key = border
        self._toned_init()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignCenter)
        self._icon_label = ic(icon_name, int(size * 0.47), color)
        layout.addWidget(self._icon_label, 0, Qt.AlignCenter)
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        self.setStyleSheet(
            f"QFrame#kitAvatar {{"
            f" border: 1px solid {theme.resolve(self._border_key, tone)};"
            f" border-radius: 9px; background-color: {t.bg}; }}")
        self._icon_label.setPixmap(icons.pixmap(
            self._icon_name, int(self._size * 0.47),
            theme.resolve(self._color_key, tone), 1.6))


class _IconLabel(QLabel, _Toned):
    """线条图标：颜色按所在表面重新渲染。"""

    def __init__(self, name, size, color, stroke):
        super().__init__()
        self._spec = (name, size, color, stroke)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._toned_init()
        self._sync_tone()

    def _apply_tone(self, tone):
        name, size, color, stroke = self._spec
        self.setPixmap(icons.pixmap(name, size, theme.resolve(color, tone),
                                    stroke))


def ic(name, size=15, color=theme.TEXT_2, stroke=1.6):
    """SVG 线条图标标签。"""
    return _IconLabel(name, size, color, stroke)


# ---------------------------------------------------------------- 按钮
class _PrimaryButton(QPushButton, _Toned):
    def __init__(self, text, icon_name, small):
        super().__init__(text)
        self._icon_name = icon_name
        self._small = small
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(theme.HIT_PRIMARY if small else 44)
        self._toned_init()
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        self.setStyleSheet(
            f"QPushButton {{ background-color: {t.on_bg}; color: {t.on_fg};"
            " border: none;"
            f" border-radius: {8 if self._small else 10}px;"
            f" font-size: {theme.text_size(11 if self._small else 12)}px;"
            " font-weight: 600;"
            f" padding: 0 {14 if self._small else 20}px; }}"
            f"QPushButton:hover {{ background-color: {t.on_hover};"
            f" color: {t.on_fg}; }}"
            f"QPushButton:pressed {{ background-color: {t.on_pressed}; }}"
            f"QPushButton:focus {{ border: 2px solid {t.focus}; }}"
            "QPushButton:disabled { background-color: transparent;"
            f" color: {t.disabled_fg}; border: 1px solid {t.track}; }}")
        if self._icon_name:
            self.setIcon(icons.pixmap(
                self._icon_name, 14, theme.resolve(theme.TEXT_ON_ACCENT, tone)
                if tone == theme.INK else t.on_fg, 2))
            self.setIconSize(QSize(14, 14))


class _GhostButton(QPushButton, _Toned):
    def __init__(self, text, small, icon_name, danger=False):
        super().__init__(text)
        self._icon_name = icon_name
        self._small = small
        self._danger = danger
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(theme.HIT_SMALL if small else 44)
        self._toned_init()
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        if self._danger:
            color, border, hover_bg = t.err, t.err_line, t.err_bg
        else:
            color, border, hover_bg = t.fg, t.line_strong, t.hover
        self.setStyleSheet(
            "QPushButton { background-color: transparent;"
            f" color: {color}; border: 1px solid {border};"
            f" border-radius: {8 if self._small else 10}px;"
            f" font-size: {theme.text_size(11 if self._small else 12)}px;"
            " font-weight: 500;"
            f" padding: 0 {14 if self._small else 20}px; }}"
            f"QPushButton:hover {{ background-color: {hover_bg};"
            f" border-color: {t.err if self._danger else t.mid}; }}"
            f"QPushButton:focus {{ border: 2px solid {t.focus}; }}"
            "QPushButton:disabled { color: "
            f"{t.disabled_fg}; border-color: {t.track}; }}")
        if self._icon_name:
            icon_color = (t.err if self._danger
                          else theme.resolve(theme.TEXT_MAIN, tone))
            self.setIcon(icons.pixmap(self._icon_name, 13, icon_color, 1.8))
            self.setIconSize(QSize(13, 13))


def primary_button(text, icon_name=None, small=True):
    return _PrimaryButton(text, icon_name, small)


def ghost_button(text, small=True, icon_name=None, danger=False):
    return _GhostButton(text, small, icon_name, danger)


# ---------------------------------------------------------------- 页头
class PageHead(QWidget):
    """CSS .page-head：左侧三行文字，右侧动作区顶对齐。

    compact 模式（窄窗口）时动作按钮移到描述下方并左对齐，避免把
    标题区挤成两行小字。MainWindow 会通过 findChildren 统一切换。
    """

    def __init__(self, eyebrow_text, title, desc, actions=(), parent=None):
        super().__init__(parent)
        self._compact = False
        self._title_text = title
        self._desc_text = desc
        self._actions = list(actions)

        self._outer = QHBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(20)

        self._text_wrap = QWidget()
        text = vbox(0, (0, 0, 0, 0), self._text_wrap)
        self._eyebrow_label = eyebrow(eyebrow_text)
        text.addWidget(self._eyebrow_label)
        self._title_label = lbl(title, 24, theme.TEXT_MAIN, 600, False, -0.7)
        self._title_label.setContentsMargins(0, 9, 0, 0)
        if desc:
            self._title_label.setToolTip(str(desc))
        text.addWidget(self._title_label)
        self._outer.addWidget(self._text_wrap, 1)

        self._action_row = hbox(8, (0, 0, 0, 0))
        self._action_row.setAlignment(Qt.AlignVCenter)
        for item in self._actions:
            self._action_row.addWidget(item)
        self._action_holder = QWidget()
        self._action_holder.setLayout(self._action_row)
        self._outer.addWidget(self._action_holder, 0, Qt.AlignTop)

    def set_compact(self, compact):
        compact = bool(compact)
        if compact == self._compact:
            return
        self._compact = compact
        self._outer.setDirection(
            QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        self._outer.setSpacing(12 if compact else 20)
        if compact:
            self._outer.setAlignment(self._action_holder, Qt.AlignLeft)
            self._title_label.setFont(font(22, 600, ls=-0.6))
            self._title_label.setContentsMargins(0, 7, 0, 0)
        else:
            self._outer.setAlignment(self._action_holder, Qt.AlignTop)
            self._title_label.setFont(font(24, 600, ls=-0.7))
            self._title_label.setContentsMargins(0, 9, 0, 0)

    def set_eyebrow(self, text):
        self._eyebrow_label.setText(str(text))

    def set_title(self, text):
        self._title_text = str(text)
        self._title_label.setText(self._title_text)

    def set_desc(self, text):
        """说明文字不再占版面，只作为标题的悬停提示。"""
        self._desc_text = str(text or "")
        self._title_label.setToolTip(self._desc_text)

    @property
    def desc_label(self):
        """历史接口：说明已改为 tooltip，不再有独立标签。"""
        return None


def page_head(eyebrow_text, title, desc, actions=()):
    """保持旧调用点不变，返回可按 compact 重排的 PageHead。"""
    return PageHead(eyebrow_text, title, desc, actions)


def vspace(height):
    spacer = QWidget()
    spacer.setFixedHeight(height)
    return spacer


# ---------------------------------------------------------------- 卡片头 / 键值行
def card_head(title, note="", note_widget=None):
    widget = QWidget()
    layout = hbox(12, (0, 0, 0, 0), widget)
    layout.addWidget(lbl(title, 11, theme.TEXT_MAIN, 600))
    layout.addStretch()
    if note_widget is not None:
        layout.addWidget(note_widget)
    elif note:
        layout.addWidget(lbl(note, 8, theme.TEXT_4, 400, True, 0.8))
    return widget


def kv_row(key, value, value_color=theme.TEXT_MAIN, key_size=9,
           value_size=9):
    widget = QWidget()
    layout = hbox(10, (0, 7, 0, 7), widget)
    layout.setAlignment(Qt.AlignVCenter)
    layout.addWidget(lbl(key, key_size, theme.TEXT_3))
    layout.addStretch()
    layout.addWidget(lbl(value, value_size, value_color, 400, True, 0.2))
    return widget


def setting_row(title, desc=None, control=None, desc_widget=None):
    """统一的设置行：左侧标题+说明，右侧控件垂直居中。

    行高固定为 ``theme.ROW_MIN_HEIGHT``，设置页、下载页与历史页的
    「左标签右控件」行保持一致节奏。
    """
    row = QWidget()
    row.setMinimumHeight(theme.ROW_MIN_HEIGHT)
    layout = hbox(18, (0, 6, 0, 6), row)
    layout.setAlignment(Qt.AlignVCenter)
    text = vbox(0, (0, 0, 0, 0))
    text.addWidget(lbl(title, 10, theme.TEXT_MAIN, 500))
    detail = desc_widget if desc_widget is not None else lbl(
        desc or "", 8, theme.TEXT_3)
    detail.setContentsMargins(0, 3, 0, 0)
    text.addWidget(detail)
    layout.addLayout(text, 1)
    if control is not None:
        holder = QWidget()
        box = hbox(6, (0, 0, 0, 0), holder)
        box.setAlignment(Qt.AlignVCenter)
        if isinstance(control, QLayout):
            box.addLayout(control)
        else:
            box.addWidget(control)
        layout.addWidget(holder, 0, Qt.AlignVCenter)
    return row


# ---------------------------------------------------------------- 统计块
class Metric(QWidget):
    """CSS .metric：9px 灰色标签 + 21px 数值 + 9px 单位。"""

    def __init__(self, key, value="--", unit="", value_size=21, parent=None):
        super().__init__(parent)
        layout = vbox(0, (0, 0, 0, 0), self)
        layout.addWidget(lbl(key, 9, theme.TEXT_3))
        row = hbox(3, (0, 5, 0, 0))
        self._value = lbl(value, value_size, theme.TEXT_MAIN, 600, False,
                          -value_size * 0.035)
        row.addWidget(self._value)
        if unit:
            unit_label = lbl(unit, 9, theme.TEXT_3)
            unit_label.setContentsMargins(0, 3, 0, 2)
            row.addWidget(unit_label, 0, Qt.AlignBottom)
        row.addStretch()
        layout.addLayout(row)

    def set_value(self, text):
        self._value.setText(text)


class MiniGrid(QFrame, _Toned):
    """1px 分隔线的统计格子（mini-grid / stat-strip）。"""

    def __init__(self, items, columns=2, padding=(11, 12), parent=None,
                 tone=None):
        super().__init__(parent)
        self.setObjectName("kitMiniGrid")
        self._items = list(items)
        self._columns = columns
        self._padding = padding
        self._cells = []
        if tone:
            theme.mark_tone(self, tone)
        self._toned_init()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(1)
        for index, (key, value, unit, color) in enumerate(self._items):
            cell = QFrame()
            cell.setObjectName("kitMiniCell")
            box = vbox(0, (self._padding[0], self._padding[1],
                           self._padding[0], self._padding[1]), cell)
            box.addWidget(lbl(key, 8, theme.TEXT_4, 400, False, 0.6))
            row = hbox(3, (0, 0, 0, 0))
            row.addWidget(lbl(value, 17, color, 600, False, -0.5))
            if unit:
                unit_label = lbl(unit, 8, theme.TEXT_3)
                unit_label.setContentsMargins(0, 6, 0, 0)
                row.addWidget(unit_label, 0, Qt.AlignBottom)
            row.addStretch()
            box.addLayout(row)
            grid.addWidget(cell, index // columns, index % columns)
            self._cells.append(cell)
        for index in range(columns):
            grid.setColumnStretch(index, 1)
        self._sync_tone()

    def _apply_tone(self, tone):
        t = theme.TONES[tone]
        # 格子与卡面同色，只用 1px 的发丝线分隔；不再用更亮的 raised 面，
        # 避免文字落在一组突兀的「浮框」里。
        self.setStyleSheet(
            f"QFrame#kitMiniGrid {{ background-color: {t.line};"
            " border-radius: 9px; }")
        for cell in self._cells:
            cell.setStyleSheet(
                f"QFrame#kitMiniCell {{ background-color: {t.bg};"
                " border: none; border-radius: 0; }")


# ---------------------------------------------------------------- 自绘可视化
class ScoreRing(QWidget):
    """环形分数：6px 环宽、墨色弧 + 极淡底环，中心分数 + 等宽小标题。"""

    def __init__(self, size=142, score=0, caption="HEALTH SCORE",
                 score_size=44, caption_size=8, parent=None):
        super().__init__(parent)
        self._score = max(0, min(100, int(score)))
        self._caption = caption
        self._score_size = score_size
        self._caption_size = caption_size
        self._unknown = False
        self.setFixedSize(size, size)

    def set_score(self, score, color=None, caption=None):
        self._score = max(0, min(100, int(score)))
        self._unknown = False
        if caption is not None:
            self._caption = caption
        self.update()

    def set_unknown(self, caption="HEALTH SCORE"):
        self._unknown = True
        self._caption = caption
        self.update()

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        inset = 6.0
        rect = QRectF(inset / 2, inset / 2, side - inset, side - inset)

        pen = QPen(QColor(tone.track), inset)
        pen.setCapStyle(Qt.FlatCap)
        painter.setPen(pen)
        painter.drawArc(rect, 0, 360 * 16)

        if not self._unknown and self._score > 0:
            pen = QPen(QColor(tone.fg), inset)
            pen.setCapStyle(Qt.FlatCap)
            painter.setPen(pen)
            painter.drawArc(rect, 90 * 16, -int(self._score * 3.6 * 16))

        painter.setPen(QColor(tone.fg))
        painter.setFont(font(self._score_size, 600, ls=-self._score_size * 0.06))
        value_rect = QRectF(0, side / 2 - self._score_size * 0.62,
                            side, self._score_size * 1.1)
        painter.drawText(value_rect, Qt.AlignCenter,
                         "—" if self._unknown else str(self._score))

        painter.setPen(QColor(tone.fg4))
        painter.setFont(font(self._caption_size, 400, True,
                             self._caption_size * 0.18))
        cap_rect = QRectF(0, side / 2 + self._score_size * 0.42,
                          side, self._caption_size * 2)
        painter.drawText(cap_rect, Qt.AlignHCenter | Qt.AlignTop, self._caption)
        painter.end()


class Gauge(QWidget):
    """180° 速度仪表：刻度、弧、指针与中央读数，尺寸按 460×260 等比缩放。"""

    def __init__(self, max_value=600, parent=None):
        super().__init__(parent)
        self._value = 0.0
        self._max = float(max_value)
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_value(self, value, max_value=None):
        self._value = max(0.0, float(value))
        if max_value:
            self._max = float(max_value)
        self.update()

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        scale = min(w / 460.0, h / 260.0)
        painter.translate((w - 460 * scale) / 2.0, (h - 260 * scale) / 2.0)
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
        for i in range(25):
            angle = math.radians(-90 + i * 7.5)
            r1 = 173 if i % 4 == 0 else 180
            painter.setPen(QPen(
                QColor(tone.mid if i % 4 == 0 else tone.track), 1))
            painter.drawLine(
                QPointF(cx + r1 * math.sin(angle), cy - r1 * math.cos(angle)),
                QPointF(cx + 188 * math.sin(angle), cy - 188 * math.cos(angle)))

        # 指针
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

        # 刻度文字
        painter.setPen(QColor(tone.fg3))
        painter.setFont(font(8, 400, True))
        for x, y, text in ((25, 247, "0"), (85, 92, "150"), (230, 31, "300"),
                           (375, 92, "450"), (435, 247, "600")):
            painter.drawText(QRectF(x - 24, y - 10, 48, 12),
                             Qt.AlignCenter, text)

        # 中央读数
        painter.setPen(QColor(tone.fg))
        painter.setFont(font(62, 600, ls=-3.7))
        painter.drawText(QRectF(0, 40, 460, 70), Qt.AlignCenter,
                         f"{self._value:.1f}")
        painter.end()

    def pill_pos(self, pill):
        """把胶囊放到读数下方居中（供包含 Gauge 的页面定位子控件）。"""
        return (self.width() - pill.width()) // 2, int(self.height() * 0.52) + 48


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


class Bars(QWidget):
    """柱状图：频谱 / 历史测速 / 路由器负载共用。

    每项为 (比例 0-1, 样式)，样式：on / mid / cur / best / hot / mint / ''
    """

    @staticmethod
    def _styles(tone):
        dim = QColor(tone.fg)
        dim.setAlpha(31)
        stronger = QColor(tone.fg)
        stronger.setAlpha(77)
        return {
            "": dim,
            "mid": stronger,
            "cur": QColor(tone.fg),
            "on": QColor(tone.fg),
            "best": QColor(tone.ok),
            "hot": QColor(tone.ok),
            "mint": QColor(tone.ok),
        }

    def __init__(self, values=None, gap=2, radius=1, parent=None):
        super().__init__(parent)
        self._values = list(values or [])
        self._gap = gap
        self._radius = radius
        self.setMinimumHeight(12)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_values(self, values):
        self._values = list(values)
        self.update()

    def paintEvent(self, event):
        tone = theme.on(self)
        styles = self._styles(tone)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        count = len(self._values)
        if not count:
            painter.end()
            return
        w, h = float(self.width()), float(self.height())
        bar_w = max(1.0, (w - self._gap * (count - 1)) / count)
        for index, (ratio, style) in enumerate(self._values):
            bar_h = max(1.0, h * max(0.0, min(1.0, ratio)))
            color = styles.get(style, styles[""])
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(
                QRectF(index * (bar_w + self._gap), h - bar_h, bar_w, bar_h),
                self._radius, self._radius)
        painter.end()


class Spark(QWidget):
    """设备行尾的迷你柱：2px 宽、墨色高亮一根。"""

    def __init__(self, values, highlight=-1, parent=None):
        super().__init__(parent)
        self._values = list(values)
        self._highlight = highlight
        self.setFixedHeight(14)
        self.setMinimumWidth(len(values) * 3)

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        count = len(self._values)
        if not count:
            painter.end()
            return
        h = float(self.height())
        dim = QColor(tone.fg)
        dim.setAlpha(41)
        for index, ratio in enumerate(self._values):
            color = QColor(tone.fg) if index == self._highlight else dim
            painter.fillRect(QRectF(index * 3, h - h * ratio, 2, h * ratio),
                             color)
        painter.end()


class Heatmap(QWidget):
    """活跃度热图：13px 方格、3px 间距，7 行按列排布。"""

    def __init__(self, levels, rows=7, cell=13, gap=3, parent=None):
        super().__init__(parent)
        self._levels = list(levels)
        self._rows = rows
        self._cell = cell
        self._gap = gap
        columns = max(1, math.ceil(len(self._levels) / rows))
        self.setFixedSize(columns * cell + (columns - 1) * gap,
                          rows * cell + (rows - 1) * gap)

    def paintEvent(self, event):
        tone = theme.on(self)
        alphas = (14, 36, 71, 133)
        levels = []
        for alpha in alphas:
            color = QColor(tone.fg)
            color.setAlpha(alpha)
            levels.append(color.name())
        levels.append(tone.ok)
        painter = QPainter(self)
        painter.setPen(Qt.NoPen)
        for index, level in enumerate(self._levels):
            column, row = divmod(index, self._rows)
            painter.setBrush(QColor(levels[max(0, min(4, int(level)))]))
            painter.drawRoundedRect(
                QRectF(column * (self._cell + self._gap),
                       row * (self._cell + self._gap), self._cell, self._cell),
                2, 2)
        painter.end()


class LaneChart(QWidget):
    """多线程下载泳道：默认 8 行 × 40 格。

    优先使用 ``set_segments`` 的真实分片快照（每行对应一个分片区间）；
    旧接口 ``set_progress`` 仍保留，用于没有分片数据时的整体进度回退。
    """

    def __init__(self, lanes=8, columns=40, progress=68, parent=None,
                 max_lanes=8):
        super().__init__(parent)
        self._lanes = lanes
        self._max_lanes = max(1, int(max_lanes))
        self._columns = columns
        self._progress = max(0, min(100, progress))
        self._segments = None
        self._total = 0
        self.setFixedHeight(lanes * 8 + (lanes - 1) * 5)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def _set_lane_count(self, lanes):
        lanes = max(1, min(16, int(lanes)))
        if lanes != self._lanes:
            self._lanes = lanes
            self.setFixedHeight(lanes * 8 + (lanes - 1) * 5)

    @staticmethod
    def _merge_segments(segments, lanes):
        """把超过展示行数的分片按区间合并，避免卡片高度随分片数跳动。"""
        if len(segments) <= lanes:
            return list(segments)
        per_lane = math.ceil(len(segments) / lanes)
        merged = []
        for index in range(lanes):
            chunk = segments[index * per_lane:(index + 1) * per_lane]
            if not chunk:
                continue
            start = min(item[0] for item in chunk)
            end = max(item[2] for item in chunk)
            span = sum(max(1, item[2] - item[0]) for item in chunk)
            done = sum(max(0, item[1] - item[0]) for item in chunk)
            ratio = min(1.0, done / max(1, span))
            merged.append((start, start + int((end - start) * ratio), end))
        return merged

    def set_progress(self, progress):
        self._segments = None
        self._progress = max(0, min(100, int(progress)))
        self.update()

    def set_segments(self, segments, total, lanes=None):
        """按真实分片绘制：segments 为 [(start, pos, end)]，end 为开区间。

        展示行数固定为 ``max_lanes``；分片更多时按区间合并，
        卡片高度不随并发数变化。
        """
        raw = [
            (max(0, int(start)), max(0, int(pos)), max(0, int(end)))
            for start, pos, end in (segments or [])
        ]
        self._segments = self._merge_segments(raw, self._max_lanes)
        self._total = max(0, int(total or 0))
        self._set_lane_count(self._max_lanes)
        self._progress = 0
        self.update()

    def _empty_cell(self, column, lane, tone):
        base = QColor(tone.inset)
        lighter = QColor(tone.inset).lighter(112)
        return lighter if (column + lane) % 2 == 0 else base

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        w = float(self.width())
        gap = 2.0
        cell_w = max(1.0, (w - gap * (self._columns - 1)) / self._columns)

        if self._segments is not None and self._total > 0:
            for lane in range(self._lanes):
                y = lane * 13
                if lane >= len(self._segments):
                    for column in range(self._columns):
                        painter.fillRect(
                            QRectF(column * (cell_w + gap), y, cell_w, 8),
                            self._empty_cell(column, lane, tone))
                    continue
                start, pos, end = self._segments[lane]
                start_col = min(self._columns,
                                int(round(self._columns * start / self._total)))
                pos_col = min(self._columns,
                              int(round(self._columns * pos / self._total)))
                end_col = min(self._columns,
                              int(round(self._columns * end / self._total)))
                for column in range(self._columns):
                    if start_col <= column < pos_col:
                        color = QColor(tone.ok) if (column + lane * 3) % 11 == 0 \
                            else QColor(tone.fg)
                    elif column == pos_col and column < end_col:
                        color = QColor(tone.bg)
                    else:
                        color = self._empty_cell(column, lane, tone)
                    painter.fillRect(
                        QRectF(column * (cell_w + gap), y, cell_w, 8), color)
            painter.end()
            return

        if self._progress <= 0:
            # 空闲态：棋盘格交替深浅，暗示"空槽已就绪"而不是死黑
            for lane in range(self._lanes):
                y = lane * 13
                for column in range(self._columns):
                    painter.fillRect(
                        QRectF(column * (cell_w + gap), y, cell_w, 8),
                        self._empty_cell(column, lane, tone))
            painter.end()
            return

        for lane in range(self._lanes):
            # 每条 lane 的填充有轻微错位，让并发感更明显
            ratio = min(98, self._progress + ((lane * 7) % 9) - 4)
            ratio = max(0, ratio)
            filled = round(self._columns * ratio / 100.0)
            y = lane * 13
            for column in range(self._columns):
                if column < filled - 1:
                    # 已完成：语义绿方块（稀疏点缀）或墨色
                    if (column + lane * 3) % 11 == 0:
                        color = QColor(tone.ok)
                    else:
                        color = QColor(tone.fg)
                elif column < filled:
                    # 正在写入：底色（头部高亮）
                    color = QColor(tone.bg)
                else:
                    # 未分配：棋盘格交替深浅
                    color = self._empty_cell(column, lane, tone)
                painter.fillRect(QRectF(column * (cell_w + gap), y, cell_w, 8),
                                 color)
        painter.end()


class Bar(QWidget):
    """4px 细进度条（CSS .bar）。"""

    def __init__(self, ratio=0.0, color=theme.PAPER, height=4, parent=None):
        super().__init__(parent)
        self._ratio = max(0.0, min(1.0, ratio))
        self._color = color
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_ratio(self, ratio):
        self._ratio = max(0.0, min(1.0, ratio))
        self.update()

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        h = float(self.height())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(tone.track))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), h), h / 2, h / 2)
        painter.setBrush(QColor(theme.resolve(self._color, tone)))
        painter.drawRoundedRect(
            QRectF(0, 0, max(h, self.width() * self._ratio), h), h / 2, h / 2)
        painter.end()


class Spectrum(QWidget):
    """Wi-Fi 信道占用频谱：细柱贴底，当前信道语义绿。"""

    def __init__(self, values, height=88, parent=None):
        super().__init__(parent)
        self._values = list(values)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_values(self, values):
        self._values = list(values or [])
        self.update()

    def paintEvent(self, event):
        tone = theme.on(self)
        dim = QColor(tone.fg)
        dim.setAlpha(31)
        stronger = QColor(tone.fg)
        stronger.setAlpha(77)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        count = len(self._values)
        if not count:
            painter.end()
            return
        w, h = float(self.width()), float(self.height())
        gap = 2.0
        bar_w = max(1.0, (w - gap * (count - 1)) / count)
        for index, (ratio, style) in enumerate(self._values):
            if style == "cur":
                color = QColor(tone.ok)
            elif style == "mid":
                color = stronger
            else:
                color = dim
            bar_h = max(1.0, h * ratio)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(
                QRectF(index * (bar_w + gap), h - bar_h, bar_w, bar_h), 1, 1)
        painter.end()


class ProgressRing(QWidget):
    """小号百分比环（下载进度 104px / 诊断 112px）。"""

    def __init__(self, size=104, percent=0, caption="PERCENT",
                 score_size=28, caption_size=7, parent=None):
        super().__init__(parent)
        self._percent = max(0, min(100, int(percent)))
        self._caption = caption
        self._score_size = score_size
        self._caption_size = caption_size
        self.setFixedSize(size, size)

    def set_percent(self, percent):
        self._percent = max(0, min(100, int(percent)))
        self.update()

    def paintEvent(self, event):
        tone = theme.on(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        rect = QRectF(3, 3, side - 6, side - 6)
        pen = QPen(QColor(tone.track), 6)
        pen.setCapStyle(Qt.FlatCap)
        painter.setPen(pen)
        painter.drawArc(rect, 0, 360 * 16)
        pen = QPen(QColor(tone.fg), 6)
        pen.setCapStyle(Qt.FlatCap)
        painter.setPen(pen)
        painter.drawArc(rect, 90 * 16, -int(self._percent * 3.6 * 16))

        painter.setPen(QColor(tone.fg))
        painter.setFont(font(self._score_size, 600, ls=-1.4))
        painter.drawText(QRectF(0, side / 2 - self._score_size * 0.62, side,
                                self._score_size * 1.1),
                         Qt.AlignCenter, str(self._percent))
        painter.setPen(QColor(tone.fg4))
        painter.setFont(font(self._caption_size, 400, True, 0.9))
        painter.drawText(QRectF(0, side / 2 + self._score_size * 0.42, side, 12),
                         Qt.AlignHCenter | Qt.AlignTop, self._caption)
        painter.end()
