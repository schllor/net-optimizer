"""引擎层公共类型：能力、来源与统一信息对象。

这里不依赖 Qt，也不做任何探测；只定义跨模块共享的常量与数据结构。
"""

from dataclasses import asdict, dataclass

DOWNLOAD = "download"
SPEEDTEST = "speedtest"
DNS = "dns"
CHART = "chart"
CAPABILITIES = (DOWNLOAD, SPEEDTEST, DNS, CHART)

ORIGIN_SYSTEM = "system"      # 用户自己安装，在 PATH 或常见目录
ORIGIN_MANAGED = "managed"    # 本程序按清单下载到 data/engines
ORIGIN_BUNDLED = "bundled"    # 随安装包携带
ORIGIN_BUILTIN = "builtin"    # 现有自研实现

ORIGIN_LABELS = {
    ORIGIN_SYSTEM: "系统已装",
    ORIGIN_MANAGED: "已下载",
    ORIGIN_BUNDLED: "随包内置",
    ORIGIN_BUILTIN: "内置实现",
}


class EngineError(Exception):
    """引擎层可预期的失败（安装、启动、协议解析）。"""


class EngineUnavailable(EngineError):
    """引擎当前不可用，调用方应继续尝试下一个候选。"""


@dataclass(frozen=True)
class EngineInfo:
    """注册表与设置页共用的引擎描述。"""

    id: str
    capability: str
    name: str
    version: str = ""
    origin: str = ORIGIN_BUILTIN
    path: str = ""
    license: str = ""
    source_url: str = ""
    available: bool = True
    reason: str = ""

    def as_dict(self):
        data = asdict(self)
        data["origin_label"] = ORIGIN_LABELS.get(self.origin, self.origin)
        return data
