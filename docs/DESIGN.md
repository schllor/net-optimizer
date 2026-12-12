# 设计规范（DESIGN）

> 本文件只写规则。颜色、间距、圆角的**唯一数值源**是 `src/core/theme.py`；
> 组件实现是 `src/ui/kit.py`。这里不复制具体色值，避免双源维护。

## 1. 表面与语义色

- 三种表面：墨（`theme.INK`）、纸（`theme.PAPER_TONE`）、灰（`theme.ASH`）。
- 页面只使用语义令牌：`theme.TEXT_MAIN`、`theme.TEXT_SECONDARY`、`theme.TEXT_LIGHT`、
  `theme.MINT`、`theme.WARNING`、`theme.ERROR`。
- 同一份控件代码必须能在深色/浅色下成立：取色统一走 `theme.on(widget)` 或
  `theme.resolve(token, tone)`，禁止按主题写两套分支。
- 页面、对话框、自绘控件中**禁止出现十六进制色值**；颜色只能来自主题令牌。

## 2. 间距与尺寸

- 卡片圆角 `theme.CARD_RADIUS`，卡片内边距 `theme.CARD_PADDING`。
- 设置行最小高度 `theme.ROW_MIN_HEIGHT`，行间距 `theme.ROW_GAP`。
- 控件高度统一 `theme.CONTROL_HEIGHT`，行内小按钮 `theme.INLINE_HEIGHT`。
- 页面垂直节奏统一用 `vbox(gap, margins)` 与 `theme.SECTION_GAP`，不写零散像素。

## 3. 组件复用

- 新页面必须优先复用 `src/ui/kit.py` 的 `Card`、`Segmented`、`Switch`、`Pill`、
  `AreaChart`、`Bars`、`page_head`、`setting_row`、`primary_button`、`ghost_button`。
- 需要新组件时，先判断能否用现有组件的组合完成；不能才在 `kit.py` 增加，并同步本文件。
- 不要在页面内复制样式表；QSS 片段集中在 `kit.py` 或 `theme.py`。

## 4. 字体与图标

- 字体通过 `lbl`、`mono`、`font` 的尺寸等级获取，不直接设置 `QFont` 像素值。
- 图标统一走 `src/ui/icons.py` 的 `ic()`，不引入外部图片。
- 中文字体优先使用系统字体；打包内置字体仅作回退。

## 5. 动效与可读性

- 动画受 `settings.animations` 开关控制，关闭后不得保留定时器空转。
- 文本对比度以 `tests/test_color_ratio.py` 为准；改色必须跑该测试。
- 深浅主题切换后，所有自绘控件必须重绘并重新取色。

## 6. 验收

- `pytest -q tests/test_color_ratio.py`
- `pytest -q tests/test_typography_contrast.py`
- `pytest -q tests/test_no_hardcoded_colors.py`
