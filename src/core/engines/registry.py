"""引擎注册表：能力 -> 有序候选，失败自动降级。

设计约束：
  - 默认行为不变：内置实现始终存在，并且是最后的兜底。
  - `NETHELPER_ENGINES=0` 是全局 kill switch，测试与排障都可以一键退回内置。
  - 设置只存引擎 id；解析顺序由注册顺序决定，避免把业务策略散落到 UI。
"""

import os
import threading
import time
from dataclasses import dataclass

from .types import (
    CAPABILITIES, DOWNLOAD, ORIGIN_BUILTIN, EngineError, EngineInfo,
    EngineUnavailable,
)

SETTING_KEYS = {
    DOWNLOAD: "download_engine",
    "speedtest": "speed_engine",
    "dns": "dns_engine",
    "chart": "chart_engine",
}

_LOCK = threading.RLock()
_PROVIDERS = {capability: [] for capability in CAPABILITIES}
_HEALTH = {}
_HEALTH_TTL = 30.0
_REGISTERED = False


class Provider:
    """引擎提供者：只负责可用性判断与实例创建。"""

    info: EngineInfo

    def available(self):
        """返回 (是否可用, 原因)；默认可用。"""
        return True, ""

    def create(self, **kwargs):
        raise EngineUnavailable(f"{self.info.id} 不支持创建实例")


@dataclass(frozen=True)
class Selection:
    provider: Provider
    info: EngineInfo


def register(provider):
    with _LOCK:
        bucket = _PROVIDERS.setdefault(provider.info.capability, [])
        bucket.append(provider)


def reset():
    """测试用：清空注册表与健康缓存。"""
    global _REGISTERED
    with _LOCK:
        for bucket in _PROVIDERS.values():
            bucket.clear()
        _HEALTH.clear()
        _REGISTERED = False


def bootstrap():
    """显式注册内置与外部提供者；只做导入，不探测、不启动进程。"""
    _bootstrap()


def refresh():
    """清空健康缓存；安装/移除引擎后让设置页立即看到新状态。"""
    with _LOCK:
        _HEALTH.clear()


def engines_disabled():
    return os.environ.get("NETHELPER_ENGINES", "1").strip() == "0"


def _preference(capability, settings=None):
    if settings is not None:
        try:
            return str(settings.get(SETTING_KEYS.get(capability, ""), "auto"))
        except Exception:
            return "auto"
    try:
        from core.settings import Settings
        return str(Settings().get(
            SETTING_KEYS.get(capability, ""), "auto") or "auto")
    except Exception:
        return "auto"


def _health(provider):
    key = (provider.info.capability, provider.info.id)
    now = time.monotonic()
    with _LOCK:
        cached = _HEALTH.get(key)
        if cached and now - cached[0] < _HEALTH_TTL:
            return cached[1], cached[2]
    try:
        ok, reason = provider.available()
    except Exception as exc:  # 引擎探测失败不应影响主流程
        ok, reason = False, str(exc) or type(exc).__name__
    with _LOCK:
        _HEALTH[key] = (now, bool(ok), str(reason or ""))
    return bool(ok), str(reason or "")


def _ordered(capability, bucket):
    """内置优先还是最后兜底，由能力决定；其余保持注册顺序。"""
    builtin_first = capability == "speedtest"

    def key(provider):
        is_builtin = provider.info.origin == ORIGIN_BUILTIN
        if builtin_first:
            return 0 if is_builtin else 10
        return 10 if is_builtin else 0

    return sorted(bucket, key=key)


def candidates(capability):
    """按解析顺序返回候选（含可用性），供设置页展示。"""
    _bootstrap()
    with _LOCK:
        bucket = _ordered(capability, list(_PROVIDERS.get(capability, ())))
    result = []
    for provider in bucket:
        info = provider.info
        if engines_disabled() and info.origin != ORIGIN_BUILTIN:
            ok, reason = False, "已通过 NETHELPER_ENGINES=0 关闭"
        else:
            ok, reason = _health(provider)
        result.append((provider, EngineInfo(
            id=info.id, capability=info.capability, name=info.name,
            version=info.version, origin=info.origin, path=info.path,
            license=info.license, source_url=info.source_url,
            available=ok, reason=reason)))
    return result


def select(capability, preference=None, settings=None):
    """解析能力 -> 提供者；没有任何可用项时返回 None。"""
    _bootstrap()
    with _LOCK:
        bucket = _ordered(capability, list(_PROVIDERS.get(capability, ())))
    if not bucket:
        return None

    if engines_disabled():
        for provider in bucket:
            if provider.info.origin == ORIGIN_BUILTIN:
                return Selection(provider, provider.info)
        return None

    if preference is None:
        preference = _preference(capability, settings)
    preference = str(preference or "auto").strip().lower()

    # "external" 是给新手的三段式选项：优先任何外部引擎，最后内置。
    if preference in ("external", "外部"):
        for provider in bucket:
            if provider.info.origin == ORIGIN_BUILTIN:
                continue
            ok, _reason = _health(provider)
            if ok:
                return Selection(provider, provider.info)
        preference = "auto"

    if preference != "auto":
        for provider in bucket:
            if provider.info.id.lower() != preference:
                continue
            ok, reason = _health(provider)
            if ok and not (engines_disabled()
                           and provider.info.origin != ORIGIN_BUILTIN):
                return Selection(provider, provider.info)
            break

    for provider in bucket:
        if engines_disabled() and provider.info.origin != ORIGIN_BUILTIN:
            continue
        ok, _reason = _health(provider)
        if ok:
            return Selection(provider, provider.info)
    return None


def create(capability, **kwargs):
    """解析并创建；创建失败继续尝试下一个候选。"""
    _bootstrap()
    with _LOCK:
        bucket = _ordered(capability, list(_PROVIDERS.get(capability, ())))
    if engines_disabled():
        for provider in bucket:
            if provider.info.origin == ORIGIN_BUILTIN:
                return provider.create(**kwargs), provider.info
        raise EngineUnavailable("内置引擎缺失")

    preference = _preference(capability)
    if preference in ("external", "外部"):
        ordered = sorted(
            bucket, key=lambda p: p.info.origin == ORIGIN_BUILTIN)
    else:
        ordered = sorted(
            bucket,
            key=lambda p: (preference != "auto"
                           and p.info.id.lower() != preference),
        )
    last_error = None
    for provider in ordered:
        if engines_disabled() and provider.info.origin != ORIGIN_BUILTIN:
            continue
        ok, reason = _health(provider)
        if not ok:
            last_error = reason
            continue
        try:
            return provider.create(**kwargs), provider.info
        except EngineError as exc:
            last_error = str(exc)
            continue
    if last_error:
        raise EngineUnavailable(last_error)
    raise EngineUnavailable(f"没有可用的 {capability} 引擎")


def status(capability=None):
    """设置页用：返回所有候选的展示信息。"""
    result = []
    caps = [capability] if capability else list(CAPABILITIES)
    for cap in caps:
        for provider, info in candidates(cap):
            data = info.as_dict()
            data["preferred"] = _preference(cap)
            result.append(data)
    return result


def _bootstrap():
    global _REGISTERED
    with _LOCK:
        if _REGISTERED:
            return
        _REGISTERED = True
    try:
        # 延迟导入，避免 core.engines -> core.settings -> ... 的循环。
        from . import builtin  # noqa: F401  (register 在模块导入时执行)
        from . import aria2  # noqa: F401
        from . import librespeed  # noqa: F401
        from . import ookla  # noqa: F401
        from . import dnspython_engine  # noqa: F401
        from . import chart_provider  # noqa: F401
    except Exception:
        # 任何导入失败都允许下次重试，避免注册表永久为空。
        with _LOCK:
            _REGISTERED = False
        raise
