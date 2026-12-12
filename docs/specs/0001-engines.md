---
status: done
owner: schllor
updated: 2026-12-12
verification: pytest -q; python packaging/verify_engines.py
---

# 0001 · 能力/引擎层改造

## 背景

下载、测速、DNS、图表四个核心都是自研闭环，已到达自研天花板；同时项目文件数增长后，
AI 协作缺少路由与约束，容易出现"改一处崩一片"。本 Spec 记录引擎化的边界与验收。

## 本期做什么

1. 新增 `src/core/engines/`：类型、注册表、发现、安装、进程管理、内置包装。
2. 下载：接入 aria2 JSON-RPC，保留现有 `Downloader` 作为内置引擎。
3. 测速：接入 librespeed-cli；Ookla 仅检测用户已安装，不下载、不分发。
4. DNS：接入 dnspython，保留手写 UDP 实现作为内置引擎。
5. 图表：抽象 `AreaChart` 提供者，pyqtgraph 仅作为可选构建。
6. 设置页新增"引擎"卡片；新增 `AGENTS.md`、`DESIGN.md`、Spec/ADR 与文档测试。

## 本期不做什么

- 不换语言、不重写 UI、不改现有内置核心的行为。
- 不引入 WinDivert/Npcap/设备真实限速。
- 不做引擎市场或远程任意清单。
- 不打包 Ookla，不引入 QtCharts。

## 允许改动目录

`src/core/engines/`、`src/ui/charts/`、`src/core/settings.py`、`src/ui/pages/settings.py`、
`src/ui/pages/downloader.py`、`src/ui/pages/speed.py`、`src/ui/workers.py`、`src/main.py`、
`packaging/`、`tests/`、`docs/`、根目录记忆文件。

## 必须复用

- `src/core/cmd_utils.py` 的 `subprocess_kwargs()`（隐藏控制台）。
- `src/core/paths.py` 的 `get_data_dir()` / `get_app_dir()`。
- `src/core/downloader.py` 的 `validate_url()` / `is_private_host()`。
- `src/core/net_quality.py` 的 `summarize()` / 吞吐统计。
- `src/ui/kit.py` 的 `AreaChart` 接口（`set_series`）。
- `src/ui/workers.py` 的 `TaskWorker` 契约。

## 验收命令

```
pytest -q
pytest -q tests/test_engines_registry.py tests/test_docs.py
```

## 风险与回退

- 外部引擎不可用：自动回退内置；`NETHELPER_ENGINES=0` 全局关闭。
- 许可证：aria2 GPL-2.0+、librespeed LGPL-3.0 按独立进程聚合；Ookla 仅检测。
- 外部测速无实时曲线：默认仍用内置，外部模式在页面明确提示。
- 文档腐烂：`tests/test_docs.py` 校验路由、行数、Spec 生命周期与清单字段。

## 验收记录（2026-12-12）

- `pytest -q`：433 项全部通过（含 10 个引擎/图表/文档测试文件）。
- `python packaging/verify_engines.py`：清单字段、HTTPS、许可证、SHA-256 全部通过。
- 真实安装：aria2 1.37.0 与 librespeed-cli 1.0.14 均通过 SHA-256 校验、解压并输出版本。
- 真实下载：本地 HTTP 1MB 文件经 aria2 RPC 下载，最终文件 SHA-256 与源一致。
- 真实 DNS：dnspython 对 223.5.5.5 查询成功；DoH 在缺少 httpx 时自动回退内置实现并成功。
- 启动：offscreen 下 import+构造 298ms、首帧约 1.38s、RSS 104MB（基线 102MB）。
- UI：设置页在 1024/1100/1280 宽度下均无横向滚动；引擎卡片与四个选择项可正常渲染。
- 图表契约：`SeriesChart` + `painter.py` / `pg.py` 双实现均通过 `isinstance` 与 `set_series` 测试。
- 来源徽标：下载页显示「引擎：内置 / aria2c / 内置（已回退）」，测速页显示「引擎：内置（实时曲线） / LibreSpeed CLI」。
