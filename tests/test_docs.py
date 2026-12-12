"""文档即记忆：校验路由、行数、Spec 生命周期与引擎清单。

这些断言故意做成"会失败"的检查：文档腐烂时先让 CI 报警，
而不是等 AI 在错误的路由上改错代码。
"""

import json
import re
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SPEC_KEYS = ("status", "owner", "updated", "verification")
SPEC_STATUS = {"draft", "active", "done", "superseded"}
MAX_AGENTS_LINES = 100


def _read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def _front_matter(text):
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    block = text[3:end]
    data = {}
    for line in block.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            data[key.strip()] = value.strip()
    return data


def _path_tokens(text):
    """提取反引号中的路径；命令、URL、通配符不算路由。"""
    tokens = []
    for raw in re.findall(r"`([^`\n]+)`", text):
        token = raw.strip()
        if not token or " " in token or token.startswith("http"):
            continue
        if "*" in token or "?" in token:
            continue
        token = token.split("::", 1)[0]
        if "/" not in token and "\\" not in token:
            continue
        tokens.append(token.replace("\\", "/").rstrip("/"))
    return tokens


def test_agents_routing_paths_exist():
    text = _read("AGENTS.md")
    missing = [token for token in _path_tokens(text)
               if token and not (ROOT / token).exists()]
    assert not missing, f"AGENTS.md 中不存在的路由：{missing}"


def test_agents_is_short():
    lines = _read("AGENTS.md").splitlines()
    assert len(lines) <= MAX_AGENTS_LINES, (
        f"AGENTS.md 有 {len(lines)} 行，超过 {MAX_AGENTS_LINES} 行；"
        "请把细节移到 docs/")


def test_claude_points_to_agents():
    assert _read("CLAUDE.md").strip() == "@AGENTS.md"


def test_design_has_no_raw_colors():
    text = _read("docs/DESIGN.md")
    matches = re.findall(r"#[0-9a-fA-F]{6,8}\b", text)
    assert not matches, f"DESIGN.md 不应复制色值：{matches}"


def test_design_theme_tokens_exist():
    from core import theme

    text = _read("docs/DESIGN.md")
    tokens = set(re.findall(r"theme\.([A-Z][A-Z0-9_]*)", text))
    missing = sorted(name for name in tokens if not hasattr(theme, name))
    assert not missing, f"DESIGN.md 引用了不存在的主题令牌：{missing}"


def test_specs_have_lifecycle_metadata():
    for path in sorted((ROOT / "docs/specs").glob("*.md")):
        meta = _front_matter(path.read_text(encoding="utf-8"))
        missing = [key for key in SPEC_KEYS if not meta.get(key)]
        assert not missing, f"{path.name} 缺少字段：{missing}"
        assert meta["status"] in SPEC_STATUS, (
            f"{path.name} 的 status 非法：{meta['status']}")
        try:
            updated = datetime.strptime(meta["updated"], "%Y-%m-%d").date()
        except ValueError as exc:
            raise AssertionError(
                f"{path.name} 的 updated 不是 YYYY-MM-DD") from exc
        if meta["status"] == "active":
            age = (date.today() - updated).days
            assert age <= 180, f"{path.name} 已 {age} 天未巡检，请更新或归档"


def test_engine_manifest_is_safe():
    path = ROOT / "packaging/engines.json"
    assert path.exists(), "缺少 packaging/engines.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    engines = manifest.get("engines")
    assert isinstance(engines, list) and engines, "清单 engines 不能为空"
    for engine in engines:
        for key in ("id", "capability", "version", "url", "license", "source"):
            assert engine.get(key), f"{engine!r} 缺少 {key}"
        assert engine["url"].startswith("https://"), (
            f"{engine['id']} 的下载地址必须是 HTTPS")
        assert engine["source"].startswith("https://"), (
            f"{engine['id']} 的源码地址必须是 HTTPS")
