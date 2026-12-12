"""样式守卫：页面层禁止写十六进制色值，颜色只能来自主题令牌。

允许清单只保留图标渲染的默认参数；新增例外必须写进 ALLOWLIST 并在评审中说明。
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_ROOT = ROOT / "src/ui"
HEX_RE = re.compile(r"#[0-9a-fA-F]{6,8}\b")

# 允许的页面级色值：图标渲染 API 的默认颜色（不是页面样式）。
ALLOWLIST = {"icons.py"}


def test_no_hardcoded_colors_in_ui_pages():
    offenders = []
    for path in UI_ROOT.rglob("*.py"):
        if path.name in ALLOWLIST:
            continue
        text = path.read_text(encoding="utf-8")
        for match in HEX_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            offenders.append(f"{path.relative_to(ROOT)}:{line}:{match.group(0)}")
    assert not offenders, (
        "页面层出现硬编码色值，请改用 theme 令牌：\n" + "\n".join(offenders))
