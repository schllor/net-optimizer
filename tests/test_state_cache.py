"""缓存容错、清空历史与按天保留。"""

import json
from datetime import datetime, timedelta

from core.cache import CacheManager
from ui.state import AppState


def _cache_at(tmp_path):
    cache = CacheManager()
    cache.cache_dir = str(tmp_path)
    cache.cache_file = str(tmp_path / "history.json")
    cache._ensure_dir()
    return cache


def test_cache_filters_malformed_entries(tmp_path):
    cache = _cache_at(tmp_path)
    (tmp_path / "history.json").write_text(json.dumps({
        "diagnostic": [
            None,
            "bad",
            {"timestamp": "2026-01-01 00:00:00", "result": []},
        ],
        "speed": "not-a-list",
    }, ensure_ascii=False), encoding="utf-8")

    data = cache.get_all_history()
    assert len(data["diagnostic"]) == 1
    assert isinstance(data["diagnostic"][0], dict)
    assert data["speed"] == []


def test_appstate_ignores_malformed_cache(window):
    class Cache:
        def get_all_history(self):
            return {"diagnostic": [None], "speed": "bad", "wifi": [{}]}

    state = AppState(Cache())
    assert all(value is None for value in state.latest.values())


def test_clear_latest_emits_and_resets(window):
    class Cache:
        def save_result(self, kind, data):
            return True

        def get_all_history(self):
            return {}

    state = AppState(Cache())
    state.publish("speed", {"download": {"success": True}}, save=False)
    assert state.get_latest("speed")
    emitted = []
    state.results_cleared.connect(lambda: emitted.append(True))
    state.clear_latest()
    assert emitted == [True]
    assert all(value is None for value in state.latest.values())


def test_prune_by_days_removes_old_records(tmp_path):
    cache = _cache_at(tmp_path)
    cache.save_result("diagnostic", [{"name": "x"}])
    path = tmp_path / "history.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    old = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")
    data["diagnostic"][0]["timestamp"] = old
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    assert cache.prune_by_days(3) == 1
    assert cache.get_history("diagnostic") == []
