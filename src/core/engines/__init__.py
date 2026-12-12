"""引擎层入口：页面与 worker 只依赖这里的工厂函数。

默认行为由注册表决定；任何外部引擎失败都会继续尝试下一个候选，
最终落到内置实现，因此调用方可以把它当成"更聪明的构造函数"。
"""

from .registry import (
    bootstrap, candidates, create, engines_disabled, refresh, register, reset,
    select, status,
)
from .types import (
    CAPABILITIES, CHART, DNS, DOWNLOAD, ORIGIN_BUILTIN, SPEEDTEST,
    EngineError, EngineInfo, EngineUnavailable,
)


def create_downloader(url, save_dir, max_workers=None, mirror=False):
    """创建下载器；返回对象保证具备现有 Downloader 的轮询接口。"""
    instance, info = create(
        DOWNLOAD, url=url, save_dir=save_dir,
        max_workers=max_workers, mirror=mirror)
    try:
        instance.engine_info = info
    except Exception:
        pass
    return instance


def create_speedtest(config=None):
    """创建测速引擎；返回对象需实现 run_full_test/cancel。"""
    instance, info = create(SPEEDTEST, config=config)
    try:
        instance.engine_info = info
    except Exception:
        pass
    return instance


def create_chart(down=None, up=None, parent=None):
    """创建趋势图控件；优先 pyqtgraph，缺失时回退手绘。"""
    instance, info = create(CHART, down=down, up=up, parent=parent)
    try:
        instance.engine_info = info
    except Exception:
        pass
    return instance


def dns_provider(settings=None):
    """返回非内置的 DNS 适配器；内置返回 None（调用方继续走原实现）。"""
    selection = select(DNS, settings=settings)
    if selection is None or selection.info.id == "builtin":
        return None
    try:
        return selection.provider.create()
    except Exception:  # noqa: BLE001 - 创建失败等价于不可用
        return None


def install_engine(engine_id, progress_cb=None, cancel=None):
    from .install import install
    return install(engine_id, progress_cb=progress_cb, cancel=cancel)


def remove_engine(engine_id):
    from .install import remove
    return remove(engine_id)


def engine_status(capability=None):
    return status(capability)


__all__ = [
    "CAPABILITIES", "CHART", "DNS", "DOWNLOAD", "SPEEDTEST",
    "EngineError", "EngineInfo", "EngineUnavailable",
    "bootstrap", "candidates", "create", "create_chart",
    "create_downloader", "create_speedtest", "dns_provider",
    "engine_status", "engines_disabled", "install_engine",
    "refresh", "register", "remove_engine", "reset", "select", "status",
]
