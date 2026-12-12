---
status: accepted
owner: schllor
updated: 2026-12-12
---

# ADR 0002 · 外部引擎许可证策略

## 背景

外部引擎的许可证直接决定能否随包分发。

## 决定

| 组件 | 许可证 | 策略 |
| --- | --- | --- |
| aria2c | GPL-2.0+ | 独立进程聚合；随附许可证与源码地址；不修改二进制 |
| librespeed-cli | LGPL-3.0 | 独立进程；提供源码与可替换性 |
| Ookla speedtest | 专有 EULA | 只检测用户已安装，不下载、不分发 |
| dnspython | ISC | 可作为硬依赖 |
| pyqtgraph / numpy | MIT / BSD | 可作为可选构建 |
| QtCharts | GPL-3.0 | 不引入（与 MIT 冲突） |

## 后果

- 默认安装包不包含任何 GPL 二进制；按需下载由用户确认。
- 清单只允许官方 HTTPS 地址，安装前校验 SHA-256。
