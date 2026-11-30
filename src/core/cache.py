"""
本地缓存模块 - 保存诊断/修复/测速/DNS/Wi-Fi历史记录
数据保存在程序目录下的 data/cache/ 文件夹中（与 EXE 同目录，方便迁移）

性能与安全：
  - 设备别名首次读取后常驻内存，设备列表刷新时不再逐行读盘（N 次 IO -> 1 次）。
  - 历史与别名写入使用「临时文件 + 原子替换」，避免断电/崩溃产生半截 JSON。
  - 读写加可重入锁，防止后台线程与界面线程同时操作导致文件损坏。
"""

import json
import os
import threading
from datetime import datetime, timedelta

from core.paths import get_cache_dir

_HISTORY_CATEGORIES = ("diagnostic", "repair", "speed", "dns", "wifi")
_MAX_RECORDS = 20


class CacheManager:
    """缓存管理器 - 保存和读取历史操作记录"""

    def __init__(self, max_records=_MAX_RECORDS):
        self.cache_dir = get_cache_dir()
        self.cache_file = os.path.join(self.cache_dir, "history.json")
        self._lock = threading.RLock()
        self._aliases = None
        self._history_cache = None   # (mtime_ns, size, 原始 JSON 文本)
        self.last_error = ""
        self.max_records = int(max_records)
        self._ensure_dir()

    def _ensure_dir(self):
        """确保缓存目录存在"""
        os.makedirs(self.cache_dir, exist_ok=True)

    def _default_history(self):
        return {key: [] for key in _HISTORY_CATEGORIES}

    @staticmethod
    def _parse_history_text(text):
        data = None
        try:
            data = json.loads(text) if text else None
        except (json.JSONDecodeError, ValueError):
            data = None
        result = {key: [] for key in _HISTORY_CATEGORIES}
        if isinstance(data, dict):
            for key, records in data.items():
                if not isinstance(records, list):
                    records = []
                result[key] = [item for item in records
                               if isinstance(item, dict)]
        return result

    def _load_all(self):
        """读取全部缓存数据（文件缺失/损坏/字段类型异常时都不会抛错）。

        以 (mtime, size) 校验的内存文本缓存避免历史页/首页频繁重读磁盘；
        每次仍重新 ``json.loads``，调用方修改返回值不会污染缓存。
        """
        with self._lock:
            try:
                stat = os.stat(self.cache_file)
                key = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                key = None

            cached = self._history_cache
            if key is not None and cached is not None and cached[0] == key:
                return self._parse_history_text(cached[1])

            text = None
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    text = f.read()
            except (IOError, OSError):
                text = None
            if text is not None:
                self._history_cache = (key, text)
            return self._parse_history_text(text)

    def _write_json(self, path, data):
        """原子写入 JSON：先写临时文件，再一次性替换，避免文件损坏。返回是否成功。"""
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
            self.last_error = ""
            return True
        except (IOError, OSError) as e:
            self.last_error = str(e)
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            return False

    def _save_all(self, data):
        """保存全部缓存数据，返回是否成功"""
        ok = self._write_json(self.cache_file, data)
        if ok:
            self._history_cache = None
        return ok

    def save_result(self, category, result):
        """保存一条操作记录，返回是否成功（失败原因见 last_error）。"""
        with self._lock:
            data = self._load_all()
            records = data.get(category)
            if not isinstance(records, list):
                records = []
                data[category] = records

            entry = {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "result": self._serialize(result),
            }
            records.append(entry)

            limit = max(1, int(self.max_records))
            if len(records) > limit:
                data[category] = records[-limit:]

            return self._save_all(data)

    def get_history(self, category):
        """获取某个类别的历史记录"""
        return self._load_all().get(category, [])

    def get_all_history(self):
        """获取全部历史记录"""
        return self._load_all()

    def clear_history(self, category=None):
        """清除历史记录，返回是否成功写入。"""
        with self._lock:
            if category:
                data = self._load_all()
                if category in data:
                    data[category] = []
            else:
                data = self._default_history()
            return self._save_all(data)

    def prune_by_days(self, days):
        """删除早于指定天数的历史记录；days<=0 表示不按时间清理。

        返回被删除的条数；写盘失败时返回 -1。
        """
        try:
            days = int(days)
        except (TypeError, ValueError):
            days = 0
        if days <= 0:
            return 0
        cutoff = datetime.now() - timedelta(days=days)
        removed = 0
        with self._lock:
            data = self._load_all()
            for key, records in data.items():
                if not isinstance(records, list):
                    continue
                kept = []
                for record in records:
                    try:
                        stamp = datetime.strptime(
                            str(record.get("timestamp", "")),
                            "%Y-%m-%d %H:%M:%S")
                    except (TypeError, ValueError, AttributeError):
                        kept.append(record)
                        continue
                    if stamp >= cutoff:
                        kept.append(record)
                    else:
                        removed += 1
                data[key] = kept
            if not removed:
                return 0
            return removed if self._save_all(data) else -1

    def _serialize(self, obj):
        """将对象序列化为可JSON存储的格式"""
        try:
            if isinstance(obj, (str, int, float, bool, type(None))):
                return obj
            elif isinstance(obj, dict):
                return {k: self._serialize(v) for k, v in obj.items()}
            elif isinstance(obj, (list, tuple)):
                return [self._serialize(item) for item in obj]
            else:
                return str(obj)
        except Exception:
            return str(obj)

    # ---------- 设备自定义名称（按 MAC 地址存储，独立于历史记录） ----------
    def _alias_file(self):
        return os.path.join(self.cache_dir, "device_aliases.json")

    def _load_aliases(self):
        """读取全部设备自定义名称 {mac: name}（首次读取后缓存到内存）"""
        with self._lock:
            if self._aliases is not None:
                return self._aliases
            aliases = {}
            try:
                if os.path.exists(self._alias_file()):
                    with open(self._alias_file(), "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        aliases = {str(k).lower(): str(v) for k, v in data.items()}
            except (json.JSONDecodeError, IOError, OSError):
                aliases = {}
            self._aliases = aliases
            return aliases

    def _save_aliases(self, aliases):
        """保存全部设备自定义名称，返回是否成功。"""
        return self._write_json(self._alias_file(), aliases)

    def get_device_alias(self, mac):
        """获取某设备的自定义名称；未设置返回空串"""
        mac = (mac or "").strip().lower()
        if not mac:
            return ""
        with self._lock:
            return self._load_aliases().get(mac, "")

    def save_device_alias(self, mac, name):
        """保存/删除设备自定义名称（name 为空则清除），返回是否落盘成功。"""
        mac = (mac or "").strip().lower()
        if not mac:
            return False
        with self._lock:
            aliases = self._load_aliases()
            name = (name or "").strip()
            previous = aliases.get(mac)
            if name:
                aliases[mac] = name
            else:
                aliases.pop(mac, None)
            if self._save_aliases(aliases):
                return True
            # 写盘失败：回滚内存，避免界面显示一个重启后会丢失的名字
            if previous is None:
                aliases.pop(mac, None)
            else:
                aliases[mac] = previous
            return False

    def get_all_device_aliases(self):
        """获取全部设备自定义名称（返回副本，避免外部误改内存缓存）"""
        with self._lock:
            return dict(self._load_aliases())
