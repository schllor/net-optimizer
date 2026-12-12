# 第三方引擎许可说明

本程序默认**不随包携带**下列外部引擎，首次使用由用户在设置页确认后，
从官方 GitHub Release 下载并按清单校验 SHA-256。安装目录为
`data/engines/<id>/<version>/`，许可证与来源同时写入 `.installed.json`。

| 引擎 | 版本 | 许可证 | 来源 |
| --- | --- | --- | --- |
| aria2c | 1.37.0 | GPL-2.0-or-later | https://github.com/aria2/aria2 |
| librespeed-cli | 1.0.14 | LGPL-3.0-only | https://github.com/librespeed/speedtest-cli |

## 分发义务

- **aria2c**：以独立进程方式调用（聚合而非链接）。分发二进制时需随附
  GPL 文本并提供对应源码地址；本项目不修改 aria2 源码。
- **librespeed-cli**：以独立进程方式调用。需随附 LGPL 文本与源码地址，
  并允许用户替换该可执行文件。
- **Ookla Speedtest CLI**：许可证禁止再分发。本程序只检测用户自行安装的
  `speedtest.exe`，不下载、不打包。

Python 依赖与许可证：

| 依赖 | 许可证 |
| --- | --- |
| PySide6 / Qt | LGPL-3.0（Qt Charts 为 GPL-3.0，本项目不使用） |
| psutil | BSD-3-Clause |
| dnspython | ISC |
| pyqtgraph（可选） | MIT |
| numpy（可选） | BSD-3-Clause |
