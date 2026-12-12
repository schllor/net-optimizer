#!/usr/bin/env python
"""校验外部引擎清单：HTTPS、许可证、SHA-256 与可执行文件字段。

发布前必须运行：
    python packaging/verify_engines.py
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHA256_RE = re.compile(r"[0-9a-fA-F]{64}")
REQUIRED = ("id", "capability", "name", "version", "url", "sha256",
            "archive", "exe", "license", "source")
CAPABILITIES = {"download", "speedtest", "dns", "chart"}


def verify(path):
    errors = []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"无法读取清单：{exc}"]
    engines = data.get("engines")
    if not isinstance(engines, list) or not engines:
        return ["engines 必须是非空数组"]

    seen = set()
    for index, engine in enumerate(engines):
        label = engine.get("id") or f"#{index}"
        missing = [key for key in REQUIRED if not engine.get(key)]
        if missing:
            errors.append(f"{label} 缺少字段：{', '.join(missing)}")
            continue
        if label in seen:
            errors.append(f"{label} 重复")
        seen.add(label)
        if engine["capability"] not in CAPABILITIES:
            errors.append(f"{label} capability 非法：{engine['capability']}")
        for key in ("url", "source"):
            if not str(engine[key]).startswith("https://"):
                errors.append(f"{label} 的 {key} 必须是 HTTPS")
        if not SHA256_RE.fullmatch(str(engine["sha256"])):
            errors.append(f"{label} 的 sha256 不是 64 位十六进制")
        if engine.get("archive") not in ("zip",):
            errors.append(f"{label} 仅支持 zip 压缩包")
        if not str(engine.get("exe", "")).lower().endswith(".exe"):
            errors.append(f"{label} 的 exe 必须是 .exe")
        size = engine.get("size")
        if size is not None and (not isinstance(size, int) or size <= 0):
            errors.append(f"{label} 的 size 非法")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description="校验 engines.json")
    parser.add_argument(
        "--manifest", default=str(ROOT / "packaging" / "engines.json"))
    args = parser.parse_args(argv)
    errors = verify(args.manifest)
    if errors:
        for error in errors:
            print(f"[FAIL] {error}")
        return 1
    print(f"[OK] {args.manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
