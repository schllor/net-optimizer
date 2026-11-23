# 网络优化助手

面向电脑新手小白的 Windows 网络诊断与优化工具。无需任何网络技术知识，点几下按钮即可完成常见网络故障的排查与修复。

基于 **Python + PySide6 (Qt6)** 开发，界面采用黑白极简风格。

---

## 功能特性

| 功能 | 说明 |
| --- | --- |
| 一键诊断 | 自动检查网卡、IP、网关、DNS、互联网连通性、代理等多项状态（7 项检测并发执行），可复制或**导出报告** |
| 一键修复 | 刷新 DNS 缓存、重置 Winsock / TCP-IP、释放重获 IP、清除代理，修复后可一键重新诊断 |
| 网速测试 | HTTP 首字节延迟（P50/P95/抖动/丢包）+ 多流并发上下行，按稳定窗口计算速度，测试过程可随时取消 |
| DNS 优化 | 多轮热/冷域名查询，按 P95 排名，推荐最优 DNS，并校验 DoH 可用性；支持备份后恢复自动获取 |
| Wi-Fi 检测 | 原生 WlanAPI 读取信号强度、信道、速率；可扫描附近网络并给出信道建议 |
| 局域网设备 | 读取系统邻居表并用 ARP 验证在线状态，支持**自定义设备名称**、限速 / 封禁操作引导 |
| 多线程下载器 | 动态分块 + 自适应并发 + 多源加速，支持暂停 / 取消 / 断点续传，大文件自动提速 |
| 设置 | 测速时长、DNS 轮数、历史条数、下载并发连接、原生 API 开关、VPN 流量统计与界面动画 |


## 快速开始

### 方式一：直接运行（普通用户）

从 [Releases](../../releases) 下载 `网络优化助手.exe`，双击即可运行，**免安装**。

> 部分修复功能需要管理员权限。若修复失败，请右键选择「以管理员身份运行」。

### 方式二：从源码运行（开发者）

```bash
git clone <本仓库地址>
cd Windows
pip install -r requirements-dev.txt   # 仅运行程序可用 requirements.txt
python src/main.py
```

运行环境：Python 3.9+ / Windows 10 及以上（Qt6 已不再支持 Windows 7/8）。

### 方式三：运行测试

```bash
pip install -r requirements-dev.txt
pytest
```

`tests/conftest.py` 会自动把 `src/` 加入导入路径，并以 `QT_QPA_PLATFORM=offscreen` 运行，无需真实显示器。

---

## 从源码打包 EXE

```bash
pip install -r requirements-dev.txt
cd packaging
build.bat
```

或手动执行：

```bash
pyinstaller packaging/网络优化助手.spec --noconfirm --workpath packaging/build --distpath packaging/dist
```

产物位于 `packaging/dist/网络优化助手.exe`。

> **关于中文字体**：程序优先使用系统的微软雅黑 / 黑体等中文字体，仅当系统缺少中文字体时才回退到随包注册的 `src/assets/fonts/simhei.ttf`。
> 由于 SimHei 属于微软 / 中易的**专有字体**，本仓库不包含该文件。若你需要完全脱离系统字体的独立打包，请自行将合法的字体文件放入 `src/assets/fonts/` 目录。

---

## 项目结构

```
.
├── src/                      # 应用源码（运行与打包的根目录）
│   ├── main.py               # 程序入口：字体、图标与主窗口装配
│   ├── core/                 # 核心逻辑（与界面无关）
│   │   ├── diagnostic.py     #   网络诊断
│   │   ├── repair.py         #   网络修复
│   │   ├── speed_test.py     #   网速测试
│   │   ├── net_quality.py    #   延迟统计、抖动与稳定窗口吞吐
│   │   ├── dns_optimizer.py  #   DNS 测速、DoH 校验与切换
│   │   ├── wifi_check.py     #   Wi-Fi 检测
│   │   ├── lan_scan.py       #   局域网设备扫描
│   │   ├── winapi_common.py  #   原生 API 加载与 WLAN 会话
│   │   ├── winapi_wifi.py    #   WlanAPI：当前连接与 BSS 扫描
│   │   ├── winapi_net.py     #   GetAdaptersAddresses：DNS 服务器
│   │   ├── winapi_arp.py     #   GetIpNetTable2 / SendARP 邻居探测
│   │   ├── admin.py          #   管理员权限检测与提权
│   │   ├── settings.py       #   用户设置（JSON 原子写入）
│   │   ├── report.py         #   报告渲染与导出（MD/JSON/TXT）
│   │   ├── net_snapshot.py   #   当前网络快照（SSID/IP/网关/DNS/速率）
│   │   ├── traffic_monitor.py#   实时流量采集
│   │   ├── cache.py          #   历史记录与设备名称缓存
│   │   ├── cmd_utils.py      #   系统命令封装
│   │   ├── netinfo.py        #   路由、网关与 DNS 信息解析
│   │   ├── theme.py          #   设计令牌：颜色、圆角、按钮与卡片样式
│   │   ├── version.py        #   版本号
│   │   └── paths.py          #   运行路径处理（源码 / 打包）
│   ├── ui/
│   │   ├── main_window.py    #   主窗口：模块装配、导航、线程生命周期
│   │   ├── shell.py          #   窗口骨架：侧边栏、内容区、全局样式与调色板
│   │   ├── titlebar.py       #   自绘标题栏（无边框窗口的拖动与窗口按钮）
│   │   ├── responsive.py     #   断点、两列转单列与页面滚动
│   │   ├── state.py          #   AppState：最近结果、快照与流量信号
│   │   ├── toast.py          #   轻量操作反馈
│   │   ├── workers.py        #   后台工作线程（诊断/修复/测速/DNS/Wi-Fi/扫描/下载/流量）
│   │   ├── widgets.py        #   自定义控件（信号弧、评分环、延迟条、彗星进度条）
│   │   └── pages/            #   十个功能页面（按功能拆分的 mixin）
│   │       ├── home.py       #     首页
│   │       ├── diagnose.py   #     网络诊断
│   │       ├── repair.py     #     网络修复
│   │       ├── speed.py      #     网速测试
│   │       ├── dns.py        #     DNS 优化
│   │       ├── devices.py    #     设备管理
│   │       ├── wifi.py       #     Wi-Fi 检测
│   │       ├── downloader.py #     多线程下载器
│   │       ├── history.py    #     历史记录
│   │       └── settings.py   #     设置
│   └── assets/               # 随包资源
│       ├── fonts/            #   字体目录（不含专有字体）
│       └── icons/            #   应用图标 app.png / app.ico
├── tests/                    # 单元测试（pytest）
├── packaging/                # 打包相关
│   ├── 网络优化助手.spec      #   PyInstaller 配置
│   ├── build.bat             #   一键打包脚本
│   └── pyi_rth_network_assistant.py
├── design/                   # 设计交付物
│   ├── ui-samples.html       #   黑色主题设计系统 + 10 个界面样例
│   ├── icons.html            #   5 个吉祥物图标方案总览
│   └── icons/                #   图标原图
├── docs/                     # 面向用户与开发者的文档
├── artifacts/                # 本地构建 / 截图等临时产物（不入库）
├── requirements.txt          # 运行时依赖
├── requirements-dev.txt      # 开发与打包依赖
└── pyproject.toml            # 项目元数据与 pytest 配置
```

---

## 设计稿

| 入口 | 内容 |
| --- | --- |
| [`design/ui-samples.html`](design/ui-samples.html) | 黑色主题设计系统（色板 / 字阶 / 组件）+ 10 个 1280×800 界面样例 |
| [`design/icons.html`](design/icons.html) | 5 个 Wi-Fi × 二次元吉祥物图标方案、尺寸预览与落地效果 |

两个页面都是自包含 HTML，直接用浏览器打开即可；`ui-samples.html?screen=3` 可单独预览第 3 屏。

配色约定：黑 `#040405` 为底，白 `#F3F4F6` 为骨，信号绿 `#8BFFD1` 与琥珀 `#FFC46B` 合计不超过 5% 面积。所有颜色统一在 [`src/core/theme.py`](src/core/theme.py) 定义，界面层只引用令牌，不再各自写死色值。

---

## 技术栈

- **界面**：PySide6 (Qt6)，Fusion 风格 + 自定义 QSS 主题
- **系统信息**：psutil（可选，用于流量统计兜底）
- **Windows 原生接口**：ctypes 调用 WlanAPI / IP Helper API，无需额外依赖；失败时回退 `netsh` / `ipconfig` / `arp`
- **打包**：PyInstaller（单文件；排除 Qt3D / WebEngine / Multimedia / QML / PDF / 图片解码 / 翻译包等无关组件，EXE 约 31MB）

---

## 隐私与安全说明

本项目在设计上遵循**最小权限、最小采集**原则：

- **只读扫描**：局域网设备扫描读取系统邻居表（`GetIpNetTable2` / `arp -a`），并对同子网设备发送标准 ARP 查询确认是否在线；不修改任何路由配置。
- **不篡改路由器**：限速 / 封禁等操作不会直接修改路由器设置，仅复制目标设备的 MAC 地址并引导用户在路由器管理页自行操作。
- **数据仅存本地**：诊断历史、修复记录、设备自定义名称、设置与导出报告等全部保存在程序目录的 `data/` 文件夹内（不可写时回退 `%LOCALAPPDATA%\网络优化助手`），**不上传任何服务器**，无遥测、无账号体系。
- **修复与 DNS 操作**：一键修复执行标准的网络重置命令（`ipconfig /flushdns`、`netsh winsock reset` 等），应用 DNS 前会备份原配置，失败自动回滚；所有写操作均有二次确认。
- **仓库不含隐私数据**：`.gitignore` 已屏蔽 `data/` 目录、运行日志、构建产物与专有字体，仓库中仅包含源代码与文档。

---

## 免责声明

本工具会执行网络相关的系统命令。请在使用前了解其作用，并自行承担因误操作导致的网络中断等风险。建议在修改前记录当前网络配置。

---

## 开源协议

本项目采用 MIT 协议，详见 [LICENSE](LICENSE)。

> 注意：本仓库不包含 `simhei.ttf`，该字体版权归微软 / 中易所有，请勿随本项目再分发。
