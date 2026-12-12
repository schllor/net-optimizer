# 网络优化助手 · AI 协作入口

> 只放路由、红线、命令与高风险目录。细节读 `docs/DESIGN.md` 与 `docs/specs/`。

## 1. 任务路由

| 任务 | 先读 | 主要改动 | 必跑 |
| --- | --- | --- | --- |
| 改下载 | `docs/specs/0001-engines.md` | `src/core/downloader.py`、`src/core/engines/aria2.py`、`src/ui/pages/downloader.py` | `pytest -q tests/test_downloader.py` |
| 改测速 | `docs/specs/0001-engines.md` | `src/core/speed_test.py`、`src/core/engines/librespeed.py`、`src/ui/pages/speed.py` | `pytest -q tests/test_speed_method.py` |
| 改 DNS | `docs/specs/0001-engines.md` | `src/core/dns_optimizer.py`、`src/core/engines/dnspython_engine.py`、`src/ui/pages/dns.py` | `pytest -q tests/test_dns_methods.py` |
| 改主题/组件 | `docs/DESIGN.md` | `src/core/theme.py`、`src/ui/kit.py` | `pytest -q tests/test_color_ratio.py` |
| 改设置 | `src/core/settings.py` | `src/core/settings.py`、`src/ui/pages/settings.py` | `pytest -q tests/test_settings_robust.py` |
| 改引擎/许可证 | `docs/adr/0002-engine-licensing.md` | `src/core/engines/registry.py`、`packaging/engines.json` | `pytest -q tests/test_engines_registry.py` |
| 改打包 | `docs/adr/0003-packaging-profile.md` | `packaging/网络优化助手.spec`、`packaging/engines.json` | `packaging\build.bat` |

## 2. 全局红线

- 不上传用户数据、不做遥测、不修改路由器配置。
- 新增设置键必须先写进 `settings.DEFAULTS`，否则加载时会被丢弃。
- 界面颜色只能来自 `src/core/theme.py` 的令牌；页面禁止写十六进制色值。
- 外部进程必须走 `src/core/engines/proc.py`（Job Object + 隐藏控制台）。
- 不打包 Ookla speedtest CLI，不引入 QtCharts（GPLv3 与 MIT 冲突）。
- 管理员操作必须二次确认、先备份、失败可回滚。

## 3. 命令

- 快测：`pytest -q -x tests/test_docs.py tests/test_core.py`
- 全测：`pytest -q`
- 文档校验：`pytest -q tests/test_docs.py`
- 清单校验：`python packaging/verify_engines.py`
- 打包：`packaging\build.bat`

## 4. 高风险与禁改

- 禁改：`src/assets/fonts/`（专有字体）、`packaging/dist/`、`packaging/build/`、`packaging/release/`。
- 运行时数据目录 data 不入库、不提交。
- 高风险：`src/core/downloader.py`（并发）、`src/core/winapi_*.py`（结构体布局）、`src/ui/kit.py`（自绘）、`src/ui/main_window.py`（线程生命周期）、`src/core/cmd_utils.py`（编码）。
- 改高风险文件必须说明验证方式，并附一次真实运行结果。

## 5. 继续读

`docs/DESIGN.md` → `docs/specs/` → `README.md`
