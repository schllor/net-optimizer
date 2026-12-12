"""黑白双调设计令牌：黑 ≈ 50%、白 ≈ 40%，其余是灰阶文字与语义色。

界面层只引用这里的令牌，不再各自写死色值；换肤只改这一处。

三种表面
--------
INK   黑面：画布、侧栏、状态条，以及少量用来压住画面的黑卡。
PAPER 白面：承载主要内容的纸白卡片。
ASH   灰面：标题栏、统计格等中间层，占用"剩下的"配比预算。

模块级常量（TEXT_MAIN / TEXT_3 / MINT / LINE …）是页面代码引用的"键"，
取值等于它们在黑面上的颜色。同一个键落到白面时会自动换成白面上的对应
色值：薄荷绿在黑面上是 #8bffd1，在白面上是深绿，小字才读得清。

    lbl("说明", 10, theme.TEXT_3)     # kit 控件按所在表面自动换算
    tone = theme.on(self)              # 自绘控件取当前表面的调色板
    painter.setPen(tone.fg)

配比预算（1280×800）
--------------------
黑框（侧栏 + 页头 + 留白 + 状态条）约占窗口 40%，卡片约占 52%，
灰面（标题栏 + 统计格）约占 8%。卡片以纸白为主，每页再留一小块
黑卡（约占窗口 4–8%），实测各页落在黑 49–56%、白 40–46%、灰
1–5%，语义色压在 1% 以内。
"""

import os
import re

# ---------- 表面 ----------
INK = "ink"             # 黑面调名（与墨色令牌同名但无冲突）
PAPER_TONE = "paper"    # 白面调名；PAPER 本身是纸白色值令牌
ASH = "ash"             # 灰面调名：标题栏、统计格等中间层
DEFAULT_TONE = INK      # 不在卡片里的控件（画布、对话框、浮层）按黑面处理


# ---------- 墨：黑面上的颜色，也是页面代码引用的"键" ----------
VOID = "#060606"            # 画布 / 侧栏 / 标题栏 / 状态条
BG_MAIN = VOID
BG_CARD = "#131313"         # 黑卡
BG_RAISED = "#1c1c1c"       # 卡片内的次级块 / 选中块
BG_INSET = "#0b0b0b"        # 凹槽：日志、进度槽
BG_SIDEBAR = VOID
BG_SIDEBAR_HOVER = "#151515"
SURFACE = BG_CARD
SURFACE_2 = BG_RAISED
INSET = BG_INSET

SHADOW_DARK = "#3d3d3d"     # 悬停描边 / 滚动条滑块
BORDER = "#26ffffff"        # 卡片描边
LINE = "#14ffffff"          # 极细分割线（白 8%）
LINE_STRONG = "#26ffffff"   # 需要更清楚时的描边（白 15%）

# 侧栏层级：分割线、分组标题、条目文字依次变亮
SIDEBAR_DIVIDER = "#161616"
SIDEBAR_GROUP_TEXT = "#7c7c7c"
SIDEBAR_ITEM_TEXT = "#9c9c9c"

# 侧栏管理员状态点：黑底上使用的绿/红，保证小圆点清晰可辨。
SIDEBAR_ADMIN_ON = "#3ddc97"
SIDEBAR_ADMIN_OFF = "#ff7a7a"

# 主操作在黑面上是纸白实心块；薄荷绿只出现在选中指示、进度与正向状态。
ACCENT = "#f3f3f3"
ACCENT_DARK = "#d9d9d9"
ACCENT_LIGHT = "#171717"
FOCUS = "#8bffd1"
MINT = "#8bffd1"

# 语义色：诊断与操作状态专用，合计面积压在 5% 以内
SUCCESS = "#8bffd1"
WARNING = "#ffc46b"
ERROR = "#ff8f8f"
AMBER = WARNING
MINT_DIM = "#248bffd1"      # rgba(139,255,209,.14)
MINT_DIM_SOFT = "#0f8bffd1" # 更淡的薄荷底：本机/当前等小徽标
SELECTION = "#17171a"       # 下拉列表选中行
WINDOW_CLOSE_HOVER = "#c42b1c"  # 标题栏关闭按钮悬停
MINT_LINE = "#478bffd1"     # rgba(139,255,209,.28)
AMBER_LINE = "#3fffc46b"    # rgba(255,196,107,.25)
AMBER_DIM = "#1fffc46b"
WARNING_LINE = AMBER_LINE
WARNING_LIGHT = AMBER_DIM

# 文字四级色：小字号（10–12px）在纯黑底上达到 WCAG AA 4.5:1。
TEXT_MAIN = "#f3f3f3"       # 17.3:1
TEXT_SECONDARY = "#b8b8b8"  # 9.9:1
TEXT_LIGHT = "#8c8c8c"      # 5.7:1
TEXT_2 = TEXT_SECONDARY
TEXT_3 = TEXT_LIGHT
TEXT_4 = "#7a7a7a"          # 4.7:1
TEXT_WHITE = "#ffffff"
PAPER = "#f3f3f3"           # 纸白：黑面上的线、弧与主文字
TEXT_ON_ACCENT = "#070707"

# 浅色控制台（白卡内的终端）选区：黑面选区色的反面
MID_LIGHT = "#33000000"
TEXT_ON_LIGHT = "#111111"

# 语义等级 -> 状态色（core 各评测方法返回 ok/warning/error 作为等级关键字）
LEVEL_COLORS = {
    "ok": SUCCESS,
    "warning": WARNING,
    "error": ERROR,
}

# Compact geometry for a quiet utility interface.
RADIUS = "10px"
RADIUS_SMALL = "8px"
RADIUS_PILL = "9px"

# 布局节奏：卡片、设置行与控件的统一尺寸（像素）
CARD_RADIUS = 14
CARD_PADDING = 16
ROW_MIN_HEIGHT = 44
ROW_GAP = 14
SECTION_GAP = 14
CONTROL_HEIGHT = 32
INLINE_HEIGHT = 28


class Tone:
    """一种表面上的完整调色板，取值都是 QSS / QColor 可直接用的字符串。"""

    def __init__(self, key, bg, raised, inset, fg, fg2, fg3, fg4, line,
                 line_strong, track, mid, grid, ok, warn, err, ok_bg, warn_bg,
                 err_bg, ok_line, warn_line, err_line, on_bg, on_fg,
                 on_hover, on_pressed, hover, disabled_bg, disabled_fg, focus):
        self.key = key
        # 表面：底、凸起块、凹槽
        self.bg = bg
        self.raised = raised
        self.inset = inset
        # 文字：主、次、三级、四级
        self.fg = fg
        self.fg2 = fg2
        self.fg3 = fg3
        self.fg4 = fg4
        # 发丝线、空槽、中间调数据墨、图表网格
        self.line = line
        self.line_strong = line_strong
        self.track = track
        self.mid = mid
        self.grid = grid
        # 语义色：墨色、底色、描边，以及混入底色后的不透明色调
        self.ok = ok
        self.warn = warn
        self.err = err
        self.ok_bg = ok_bg
        self.warn_bg = warn_bg
        self.err_bg = err_bg
        self.ok_line = ok_line
        self.warn_line = warn_line
        self.err_line = err_line
        self.ok_tint = _over(ok_bg, bg)
        self.warn_tint = _over(warn_bg, bg)
        self.err_tint = _over(err_bg, bg)
        # 下拉 / 列表的选中行：描边色压到凸起面上，浅深两面都够区分
        self.sel_bg = _over(line_strong, raised)
        # 实心强调（主按钮 / 选中段）与其上的文字
        self.on_bg = on_bg
        self.on_fg = on_fg
        self.on_hover = on_hover
        self.on_pressed = on_pressed
        self.hover = hover
        self.disabled_bg = disabled_bg
        self.disabled_fg = disabled_fg
        self.focus = focus

    def semantic(self, kind):
        """按 ok / warn / err 取 (墨色, 底色, 描边)。"""
        return (getattr(self, kind), getattr(self, f"{kind}_bg"),
                getattr(self, f"{kind}_line"))


def _over(argb, base):
    """把 #AARRGGBB 半透明色 premultiply 到不透明底色上，返回 #RRGGBB。"""
    value = argb.lstrip("#")
    alpha = int(value[:2], 16) / 255.0
    rgb = [int(value[i:i + 2], 16) for i in (2, 4, 6)]
    brgb = [int(base.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    out = [round(c * alpha + b * (1 - alpha)) for c, b in zip(rgb, brgb)]
    return "#%02x%02x%02x" % tuple(out)


_ink = Tone(
    key=INK,
    bg=VOID, raised=BG_RAISED, inset=BG_INSET,
    fg=TEXT_MAIN, fg2=TEXT_2, fg3=TEXT_3, fg4=TEXT_4,
    line=LINE, line_strong=LINE_STRONG, track="#1fffffff", mid="#4dffffff",
    grid="#0fffffff",
    ok=SUCCESS, warn=WARNING, err=ERROR,
    ok_bg=MINT_DIM, warn_bg=AMBER_DIM, err_bg="#3fff8f8f",
    ok_line=MINT_LINE, warn_line=AMBER_LINE, err_line="#5fff8f8f",
    on_bg=ACCENT, on_fg=TEXT_ON_ACCENT, on_hover="#ffffff",
    on_pressed=ACCENT_DARK, hover="#171717",
    disabled_bg="#171717", disabled_fg=TEXT_4, focus=FOCUS,
)

_paper = Tone(
    key=PAPER_TONE,
    bg="#f4f4f4", raised="#ffffff", inset="#e8e8e8",
    fg="#111111", fg2="#454545", fg3="#666666", fg4="#6e6e6e",
    line="#12000000", line_strong="#26000000", track="#1a000000",
    mid="#73000000", grid="#0f000000",
    ok="#0a7a50", warn="#985800", err="#c62a2a",
    ok_bg="#1a8bffd1", warn_bg="#1fffc46b", err_bg="#22ff8f8f",
    ok_line="#598bffd1", warn_line="#59ffc46b", err_line="#59ff8f8f",
    on_bg="#111111", on_fg="#ffffff", on_hover="#000000",
    on_pressed="#333333", hover="#ffffff",
    disabled_bg="#e3e3e3", disabled_fg="#8a8a8a", focus="#0a7a50",
)

# 灰面：标题栏 / 统计格等中间层，占黑白之外的配比预算。
_ash = Tone(
    key=ASH,
    bg="#8c8c8c", raised="#999999", inset="#7e7e7e",
    fg="#111111", fg2="#222222", fg3="#2e2e2e", fg4="#333333",
    line="#20000000", line_strong="#38000000", track="#26000000",
    mid="#3c000000", grid="#18000000",
    ok="#0a3c28", warn="#5a3600", err="#6e1414",
    ok_bg="#1a8bffd1", warn_bg="#1fffc46b", err_bg="#22ff8f8f",
    ok_line="#598bffd1", warn_line="#59ffc46b", err_line="#59ff8f8f",
    on_bg="#111111", on_fg="#ffffff", on_hover="#a3a3a3",
    on_pressed="#4a4a4a", hover="#a3a3a3",
    disabled_bg="#7e7e7e", disabled_fg="#565656", focus="#0a3c28",
)

# ---------------------------------------------------------------- 浅色外观
# 浅色不是简单反色：画布/侧栏改为浅灰，内容卡保持纸白，灰面（标题栏）
# 压暗一档以维持三表面层次；强调块从纸白实心翻为深墨实心。
_LIGHT_INK = Tone(
    key=INK,
    bg="#ececea", raised="#e4e4e0", inset="#d8d8d3",
    fg="#121212", fg2="#3f3f3f", fg3="#5f5f5f", fg4="#666666",
    line="#1f000000", line_strong="#33000000", track="#26000000",
    mid="#8c000000", grid="#14000000",
    ok="#0a7a50", warn="#8a5200", err="#c62a2a",
    ok_bg="#1a8bffd1", warn_bg="#1fffc46b", err_bg="#22ff8f8f",
    ok_line="#598bffd1", warn_line="#59ffc46b", err_line="#59ff8f8f",
    on_bg="#111111", on_fg="#ffffff", on_hover="#000000",
    on_pressed="#333333", hover="#e2e2de",
    disabled_bg="#e6e6e2", disabled_fg="#8a8a8a", focus="#0a7a50",
)

_LIGHT_PAPER = Tone(
    key=PAPER_TONE,
    bg="#ffffff", raised="#f7f7f4", inset="#efefeb",
    fg="#111111", fg2="#454545", fg3="#666666", fg4="#6e6e6e",
    line="#12000000", line_strong="#26000000", track="#1a000000",
    mid="#73000000", grid="#0f000000",
    ok="#0a7a50", warn="#985800", err="#c62a2a",
    ok_bg="#1a8bffd1", warn_bg="#1fffc46b", err_bg="#22ff8f8f",
    ok_line="#598bffd1", warn_line="#59ffc46b", err_line="#59ff8f8f",
    on_bg="#111111", on_fg="#ffffff", on_hover="#000000",
    on_pressed="#333333", hover="#f1f1ed",
    disabled_bg="#e9e9e5", disabled_fg="#8a8a8a", focus="#0a7a50",
)

_LIGHT_ASH = Tone(
    key=ASH,
    bg="#dededa", raised="#e8e8e4", inset="#d0d0cc",
    fg="#111111", fg2="#222222", fg3="#3a3a3a", fg4="#4a4a4a",
    line="#20000000", line_strong="#38000000", track="#26000000",
    mid="#4d000000", grid="#18000000",
    ok="#0a3c28", warn="#5a3600", err="#6e1414",
    ok_bg="#1a8bffd1", warn_bg="#1fffc46b", err_bg="#22ff8f8f",
    ok_line="#598bffd1", warn_line="#59ffc46b", err_line="#59ff8f8f",
    on_bg="#111111", on_fg="#ffffff", on_hover="#e8e8e4",
    on_pressed="#4a4a4a", hover="#e8e8e4",
    disabled_bg="#cfcfcb", disabled_fg="#565656", focus="#0a3c28",
)

TONES = {INK: _ink, PAPER_TONE: _paper, ASH: _ash}


def _build_tone_map(tone):
    """按当前令牌值构建「黑面令牌 -> 目标表面色值」映射。"""
    return {
        TEXT_MAIN: tone.fg, PAPER: tone.fg, TEXT_WHITE: tone.fg,
        TEXT_2: tone.fg2, TEXT_3: tone.fg3, TEXT_4: tone.fg4,
        MINT: tone.ok, FOCUS: tone.focus,
        WARNING: tone.warn, ERROR: tone.err,
        LINE: tone.line, LINE_STRONG: tone.line_strong,
        BORDER: tone.line_strong, SHADOW_DARK: tone.line_strong,
        SURFACE: tone.raised, SURFACE_2: tone.raised,
        BG_CARD: tone.bg, BG_RAISED: tone.raised, INSET: tone.inset,
        VOID: tone.bg,
        ACCENT: tone.on_bg, ACCENT_DARK: tone.on_pressed,
        ACCENT_LIGHT: tone.hover, TEXT_ON_ACCENT: tone.on_fg,
        MINT_LINE: tone.ok_line, MINT_DIM: tone.ok_bg,
        AMBER_LINE: tone.warn_line, AMBER_DIM: tone.warn_bg,
    }


_PAPER_OF = _build_tone_map(_paper)
_ASH_OF = _build_tone_map(_ash)
_TOKEN_MAPS = {PAPER_TONE: _PAPER_OF, ASH: _ASH_OF}
_QSS_COLOR = re.compile(r"#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b")

# ---------------------------------------------------------------- 主题切换
SCHEME = "dark"

_TOKEN_NAMES = (
    "VOID", "BG_MAIN", "BG_CARD", "BG_RAISED", "BG_INSET",
    "BG_SIDEBAR", "BG_SIDEBAR_HOVER", "SURFACE", "SURFACE_2", "INSET",
    "SHADOW_DARK", "BORDER", "LINE", "LINE_STRONG",
    "SIDEBAR_DIVIDER", "SIDEBAR_GROUP_TEXT", "SIDEBAR_ITEM_TEXT",
    "SIDEBAR_ADMIN_ON", "SIDEBAR_ADMIN_OFF",
    "ACCENT", "ACCENT_DARK", "ACCENT_LIGHT", "FOCUS", "MINT",
    "SUCCESS", "WARNING", "ERROR", "AMBER",
    "MINT_DIM", "MINT_LINE", "AMBER_LINE", "AMBER_DIM",
    "WARNING_LINE", "WARNING_LIGHT",
    "TEXT_MAIN", "TEXT_SECONDARY", "TEXT_LIGHT", "TEXT_2", "TEXT_3",
    "TEXT_4", "TEXT_WHITE", "PAPER", "TEXT_ON_ACCENT",
    "MID_LIGHT", "TEXT_ON_LIGHT",
)

_DARK_TOKENS = {name: globals()[name] for name in _TOKEN_NAMES}
_DARK_INK, _DARK_PAPER, _DARK_ASH = _ink, _paper, _ash
_DARK_PAPER_MAP = dict(_PAPER_OF)
_DARK_ASH_MAP = dict(_ASH_OF)

_LIGHT_TOKENS = {
    "VOID": "#ececea",
    "BG_MAIN": "#ececea",
    "BG_CARD": "#e4e4e0",
    "BG_RAISED": "#dcdcd7",
    "BG_INSET": "#d4d4cf",
    "BG_SIDEBAR": "#ececea",
    "BG_SIDEBAR_HOVER": "#e2e2de",
    "SURFACE": "#e4e4e0",
    "SURFACE_2": "#dcdcd7",
    "INSET": "#d4d4cf",
    "SHADOW_DARK": "#b9b9b3",
    "BORDER": "#1f000000",
    "LINE": "#14000000",
    "LINE_STRONG": "#26000000",
    "SIDEBAR_DIVIDER": "#dededa",
    "SIDEBAR_GROUP_TEXT": "#6b6b6b",
    "SIDEBAR_ITEM_TEXT": "#474747",
    "SIDEBAR_ADMIN_ON": "#0a7a50",
    "SIDEBAR_ADMIN_OFF": "#c62a2a",
    "ACCENT": "#111111",
    "ACCENT_DARK": "#333333",
    "ACCENT_LIGHT": "#f2f2ee",
    "FOCUS": "#0a7a50",
    "MINT": "#0a7a50",
    "SUCCESS": "#0a7a50",
    "WARNING": "#8a5200",
    "ERROR": "#c62a2a",
    "AMBER": "#8a5200",
    "MINT_DIM": "#1a8bffd1",
    "MINT_LINE": "#598bffd1",
    "AMBER_LINE": "#59ffc46b",
    "AMBER_DIM": "#1fffc46b",
    "WARNING_LINE": "#59ffc46b",
    "WARNING_LIGHT": "#1fffc46b",
    "TEXT_MAIN": "#121212",
    "TEXT_SECONDARY": "#3f3f3f",
    "TEXT_LIGHT": "#5f5f5f",
    "TEXT_2": "#3f3f3f",
    "TEXT_3": "#5f5f5f",
    "TEXT_4": "#666666",
    "TEXT_WHITE": "#ffffff",
    "PAPER": "#121212",
    "TEXT_ON_ACCENT": "#ffffff",
    "MID_LIGHT": "#33000000",
    "TEXT_ON_LIGHT": "#111111",
}


def system_uses_light():
    """系统是否偏好浅色：优先 Qt 6.5+ colorScheme，回退 Windows 注册表。"""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication

        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorScheme"):
            value = hints.colorScheme()
            if value == Qt.ColorScheme.Light:
                return True
            if value == Qt.ColorScheme.Dark:
                return False
    except Exception:  # noqa: BLE001 - 旧版 Qt / 无 GUI 环境
        pass
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Themes"
                    r"\Personalize") as key:
                value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return bool(value)
        except (OSError, ImportError):
            pass
    return False


def resolve_preference(preference):
    """把 dark / light / system 解析为实际方案名。"""
    if preference == "light":
        return "light"
    if preference == "system":
        return "light" if system_uses_light() else "dark"
    return "dark"


def apply_scheme(preference="dark"):
    """切换全局配色方案（dark / light / system），返回实际方案名。

    页面/控件在构建时读取模块级令牌，因此切换后需要重建界面才能完全生效；
    ``MainWindow._rebuild_ui`` 负责这一步。自绘控件在重绘时会自动取新调色板。
    """
    global SCHEME, _ink, _paper, _ash
    actual = resolve_preference(preference)
    if actual == "light":
        globals().update(_LIGHT_TOKENS)
        _ink, _paper, _ash = _LIGHT_INK, _LIGHT_PAPER, _LIGHT_ASH
        paper_map = _build_tone_map(_paper)
        ash_map = _build_tone_map(_ash)
    else:
        globals().update(_DARK_TOKENS)
        _ink, _paper, _ash = _DARK_INK, _DARK_PAPER, _DARK_ASH
        paper_map = dict(_DARK_PAPER_MAP)
        ash_map = dict(_DARK_ASH_MAP)
    TONES.clear()
    TONES.update({INK: _ink, PAPER_TONE: _paper, ASH: _ash})
    _PAPER_OF.clear()
    _PAPER_OF.update(paper_map)
    _ASH_OF.clear()
    _ASH_OF.update(ash_map)
    _TOKEN_MAPS[PAPER_TONE] = _PAPER_OF
    _TOKEN_MAPS[ASH] = _ASH_OF
    LEVEL_COLORS.clear()
    LEVEL_COLORS.update({"ok": SUCCESS, "warning": WARNING, "error": ERROR})
    SCHEME = actual
    return actual


def current_scheme():
    return SCHEME


def tone_of(widget):
    """控件所在表面的调：沿父链找最近的 ``_kit_tone``。

    找不到时按黑面处理——画布上的页头、对话框与浮层都是黑面。
    """
    node = widget
    while node is not None:
        tone = getattr(node, "_kit_tone", None)
        if tone in TONES:
            return tone
        node = node.parentWidget()
    return DEFAULT_TONE


def on(target):
    """取调色板：传入控件（按所在表面）或调名（INK / PAPER）。"""
    if isinstance(target, str):
        return TONES.get(target, TONES[DEFAULT_TONE])
    return TONES[tone_of(target)]


def resolve(color, tone):
    """把令牌键换算成 ``tone`` 表面上的色值；不认识的色值原样返回。"""
    if not isinstance(color, str) or tone not in TONES or tone == INK:
        return color
    return _TOKEN_MAPS[tone].get(color.lower(), color)


def translate_qss(sheet, tone):
    """把样式表里出现的令牌键整体换算到 ``tone`` 表面。"""
    if not sheet or tone not in TONES or tone == INK:
        return sheet
    mapping = _TOKEN_MAPS[tone]
    return _QSS_COLOR.sub(
        lambda match: mapping.get(match.group(0).lower(), match.group(0)),
        sheet)


def retone(widget):
    """通知控件"所在表面变了"：换过父控件后由 kit 自行调用。"""
    handler = getattr(widget, "_retone", None)
    if callable(handler):
        handler()


def mark_tone(widget, tone):
    """把控件标记为某种表面，后代控件据此取色。"""
    widget._kit_tone = tone
    return widget


# 侧栏导航项的状态标记（绘制由 ui.shell.NavItem 完成，样式串用于状态区分）
def nav_item_state(active=False):
    if active:
        return f"color: {TEXT_MAIN}; background-color: {BG_SIDEBAR_HOVER};"
    return "color: #6c6c6c; background-color: transparent;"


def nav_button(active=False):
    """侧栏导航项的样式表回退：选中态是比侧栏亮一档的实心块。"""
    if active:
        return (
            "QPushButton {"
            f"color: {TEXT_MAIN}; background-color: {BG_SIDEBAR_HOVER};"
            f"border: 1px solid {LINE};"
            f"border-left: 2px solid {MINT};"
            f"border-radius: {RADIUS_SMALL};"
            "text-align: left; padding-left: 10px;"
            f"font-size: {text_size(12)}px;"
            "}"
        )
    return (
        "QPushButton {"
        f"color: {SIDEBAR_ITEM_TEXT}; background-color: transparent;"
        "border: none;"
        "text-align: left; padding-left: 12px;"
        f"font-size: {text_size(12)}px;"
        "}"
        "QPushButton:hover {"
        f"color: {TEXT_MAIN}; background-color: {BG_SIDEBAR_HOVER};"
        f"border-radius: {RADIUS_SMALL};"
        "}"
    )


# ---------- 间距网格：4 / 8 / 12 / 16 / 24 / 32 ----------
SPACE_1 = 4
SPACE_2 = 8
SPACE_3 = 12
SPACE_4 = 16
SPACE_5 = 24
SPACE_6 = 32

# 命中区高度（逻辑像素）
HIT_SMALL = 32
HIT_PRIMARY = 36
HIT_NAV = 40

# ---------- 字体阶：设计稿编号 -> 真实桌面可用字号 ----------
# 设计稿大量使用 7–10px（1280×800 视觉稿），在 1080p/125% 下几乎不可读。
# 这里做一次集中映射，页面调用点无需逐个改。
_SIZE_MAP = {
    7: 10,
    8: 11,
    9: 11,
    10: 12,
    11: 13,
    12: 13,
    13: 14,
    14: 15,
    15: 16,
    16: 17,
    17: 18,
    18: 20,
    19: 20,
    20: 21,
    21: 22,
    22: 23,
    23: 24,
    24: 26,
    26: 28,
    28: 30,
    30: 32,
    34: 36,
    36: 38,
    40: 42,
    44: 46,
    48: 50,
    56: 58,
    62: 62,
}


def text_size(size):
    """把设计稿字号映射为可读字号；至少 10px，超出 62 原样返回。"""
    try:
        value = int(round(float(size)))
    except (TypeError, ValueError):
        return 12
    if value >= 62:
        return value
    return _SIZE_MAP.get(value, max(10, value))


def contrast_ratio(color_a, color_b=None):
    """计算两色对比度，供测试与设计校验使用（WCAG 相对亮度）。"""
    color_b = color_b or BG_MAIN
    def _lum(value):
        value = value.lstrip("#")
        channels = [int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        linear = [c / 12.92 if c <= 0.03928
                  else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    a, b = _lum(color_a), _lum(color_b)
    high, low = max(a, b), min(a, b)
    return (high + 0.05) / (low + 0.05)


# ---------- 黑白配比 ----------
# 目标：黑 ≈ 50%、白 ≈ 40%，其余（灰阶文字、语义色）≈ 10%。
RATIO_BLACK = 0.50
RATIO_WHITE = 0.40
RATIO_TOLERANCE = 0.06

_ACCENT_CHROMA = 40      # RGB 最大色差 ≥ 40 视为带色（语义色 / 点缀）
_BLACK_CEILING = 102     # 明度 < 40% 算黑
_WHITE_FLOOR = 153       # 明度 > 60% 算白，中间为灰


def classify_pixel(red, green, blue):
    """把一个像素归入 black / white / gray / accent（配比统计与测试共用）。"""
    high, low = max(red, green, blue), min(red, green, blue)
    if high - low >= _ACCENT_CHROMA:
        return "accent"
    lightness = (high + low) / 2.0
    if lightness < _BLACK_CEILING:
        return "black"
    if lightness > _WHITE_FLOOR:
        return "white"
    return "gray"


# CSS 字体栈：中文用雅黑，等宽用 Consolas
FONT_SANS = "Microsoft YaHei UI"
FONT_MONO = "Consolas"


def raised_card(radius=RADIUS, bg=None):
    """兼容旧调用点：黑面卡片的样式表。"""
    bg = bg or BG_CARD
    return (
        "QFrame#surfaceCard {"
        f"background-color: {bg};"
        f"border-radius: {radius};"
        f"border: 1px solid {LINE_STRONG};"
        "}"
        "QFrame#surfaceCard:hover {"
        f"border-color: {SHADOW_DARK};"
        "}"
    )
