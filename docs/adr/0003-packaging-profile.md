---
status: accepted
owner: schllor
updated: 2026-12-12
---

# ADR 0003 · 打包形态

## 背景

当前为 PyInstaller 单文件 + UPX，约 36.6MB。引擎化后新增的是按需下载的运行时组件，
不应继续放大主包。

## 决定

- 默认构建：保持单文件，不包含 aria2/librespeed 二进制，不包含 numpy/pyqtgraph。
- 完整构建：设置 `NETHELPER_CHARTS=1` 才打入图表依赖。
- 引擎安装在 `get_data_dir()/engines/<id>/<version>/`，不写入 EXE。
- 发布前用 `packaging/verify_engines.py` 校验清单的 HTTPS、许可证与 SHA-256。

## 后果

- 默认包增量目标 <2MB，启动增量 <150ms。
- 引擎首次使用需要联网下载；离线时自动回退内置。
- 单文件解压与 UPX 误报问题仍存在，后续可单独评估 onedir。
