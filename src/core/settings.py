"""用户设置：JSON 持久化、默认值与原子写入。

设置保存在数据目录下的 settings.json（与历史记录同一目录），
读取时合并默认值并做类型校验；文件损坏或字段类型异常都不会影响启动。
"""

import json
import os
import threading

from .paths import get_data_dir

DEFAULTS = {
    "download_dir": "",
    "report_dir": "",
    "speed_dl_seconds": 8,
    "speed_ul_seconds": 6,
    "dns_rounds": 3,
    "history_limit": 20,
    "download_connections": 8,
    "download_mirror": True,
    "animations": True,
    "native_api": True,
    "traffic_include_vpn": False,
    # 窗口 / 界面
    "window_geometry": "",
    "window_state": "",
    "last_page": "home",
    "appearance": "dark",          # dark / light / system
    "ui_density": "auto",          # auto / standard / compact
    "ui_font_scale": 100,          # 100 / 115 / 130（重启生效）
    "onboarded": False,
    # 测速节点与流量
    "speed_server_mode": "auto",   # auto / custom
    "speed_server_url": "",        # LibreSpeed 根地址或 cli.json 地址
    "speed_ignore_proxy": True,
    "speed_data_cap_mb": 300,      # 单次测速总流量预算（100–2000MB）
    # 托盘 / 通知 / 更新（P2 接线，先保留默认值）
    "tray_enabled": True,
    "close_to_tray": False,
    "notify_network_change": True,
    "auto_check_updates": True,
    "last_update_check": "",
    # 历史保留
    "history_retention_days": 0,   # 0 = 只按条数保留
    # 引擎（能力 -> 提供者）；auto 由注册表按能力决定顺序
    "download_engine": "auto",     # auto / external / aria2 / builtin
    "speed_engine": "auto",        # auto / external / librespeed / ookla / builtin
    "dns_engine": "auto",          # auto / external / dnspython / builtin
    "chart_engine": "auto",        # auto / external / pyqtgraph / builtin
    "engine_allow_install": True,
    "engine_install_consented": False,
}


def default_path():
    return os.path.join(get_data_dir(), "settings.json")


# ---------------------------------------------------------------- 类型校验
def _coerce_bool(value, default):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on", "开", "是"):
            return True
        if text in ("0", "false", "no", "off", ""):
            return False
    return default


def _coerce_int(value, default, minimum=None, maximum=None):
    if isinstance(value, bool):
        value = int(value)
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if minimum is not None:
        number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


def _coerce_float(value, default, minimum=None, maximum=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if minimum is not None:
        number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


def _coerce_like(default, value):
    """按默认值类型收拢用户值；无法转换时回退默认值。"""
    if isinstance(default, bool):
        return _coerce_bool(value, default)
    if isinstance(default, int) and not isinstance(default, bool):
        return _coerce_int(value, default)
    if isinstance(default, float):
        return _coerce_float(value, default)
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    return value if isinstance(value, type(default)) else default


class Settings:
    """带内存缓存与类型保护设置读写。"""

    def __init__(self, path=None):
        self.path = path or default_path()
        self._lock = threading.RLock()
        self._data = None
        self.last_error = ""

    def _load(self):
        with self._lock:
            if self._data is not None:
                return self._data
            data = dict(DEFAULTS)
            try:
                if os.path.exists(self.path):
                    with open(self.path, "r", encoding="utf-8") as f:
                        stored = json.load(f)
                    if isinstance(stored, dict):
                        for key in DEFAULTS:
                            if key in stored:
                                data[key] = _coerce_like(
                                    DEFAULTS[key], stored[key])
            except (json.JSONDecodeError, OSError, ValueError):
                pass
            self._data = data
            return data

    def get(self, key, default=None):
        data = self._load()
        return data.get(key, DEFAULTS.get(key, default))

    def get_int(self, key, default=None, minimum=None, maximum=None):
        fallback = DEFAULTS.get(key, 0 if default is None else default)
        return _coerce_int(self.get(key, fallback), fallback,
                           minimum, maximum)

    def get_float(self, key, default=None, minimum=None, maximum=None):
        fallback = DEFAULTS.get(key, 0.0 if default is None else default)
        return _coerce_float(self.get(key, fallback), fallback,
                             minimum, maximum)

    def get_bool(self, key, default=None):
        fallback = bool(DEFAULTS.get(key, bool(default)))
        return _coerce_bool(self.get(key, fallback), fallback)

    def as_dict(self):
        return dict(self._load())

    def update(self, values):
        """合并写入设置并落盘，返回是否成功（失败原因见 last_error）。"""
        with self._lock:
            data = self._load()
            for key, value in (values or {}).items():
                if key in DEFAULTS:
                    data[key] = _coerce_like(DEFAULTS[key], value)
                else:
                    data[key] = value
            self._data = data
            tmp = f"{self.path}.{os.getpid()}.tmp"
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
                self.last_error = ""
                return True
            except OSError as e:
                self.last_error = str(e)
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                return False

    def reset(self):
        """恢复默认设置。"""
        self._data = dict(DEFAULTS)
        return self.update(self._data)


def apply_runtime(settings):
    """把需要立即生效的设置同步到运行环境。"""
    os.environ["NETHELPER_NATIVE"] = (
        "1" if settings.get_bool("native_api", True) else "0")
