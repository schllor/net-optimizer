"""设置文件的类型容错与自动保存。"""

import json

from core.settings import Settings


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_valid_json_with_wrong_types_is_coerced(tmp_path):
    path = tmp_path / "settings.json"
    _write(path, {
        "speed_dl_seconds": "abc",
        "speed_ul_seconds": None,
        "history_limit": "12",
        "download_connections": "99",
        "animations": "false",
        "native_api": 0,
        "download_dir": 123,
        "window_state": ["maximized"],
    })
    settings = Settings(str(path))
    assert settings.get_int("speed_dl_seconds", 8, 3, 30) == 8
    assert settings.get_int("speed_ul_seconds", 6, 3, 20) == 6
    assert settings.get_int("history_limit", 20) == 12
    assert settings.get_int("download_connections", 8, 1, 16) == 16
    assert settings.get_bool("animations", True) is False
    assert settings.get_bool("native_api", True) is False
    assert settings.get("download_dir") == ""
    assert settings.get("window_state") == ""


def test_update_coerces_values_before_saving(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(str(path))
    assert settings.update({
        "speed_dl_seconds": "15",
        "animations": "false",
        "download_dir": 123,
    })
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["speed_dl_seconds"] == 15
    assert stored["animations"] is False
    assert stored["download_dir"] == ""


def test_speed_and_appearance_keys_are_coerced(tmp_path):
    path = tmp_path / "settings.json"
    _write(path, {
        "appearance": 5,
        "speed_server_mode": 1,
        "speed_server_url": 123,
        "speed_ignore_proxy": "off",
        "speed_data_cap_mb": "5000",
    })
    settings = Settings(str(path))
    assert settings.get("appearance") == "dark"
    assert settings.get("speed_server_mode") == "auto"
    assert settings.get("speed_server_url") == ""
    assert settings.get_bool("speed_ignore_proxy", True) is False
    assert settings.get_int("speed_data_cap_mb", 300, 100, 2000) == 2000


def test_window_form_load_survives_wrong_types(tmp_path, window):
    path = tmp_path / "settings.json"
    _write(path, {
        "speed_dl_seconds": "abc",
        "history_limit": None,
        "history_retention_days": "x",
        "download_connections": [],
        "animations": "nope",
        "download_dir": 42,
    })
    window.settings.path = str(path)
    window.settings._data = None
    window._load_settings_into_form()  # 不应抛异常
    assert window.set_speed_dl.value() == 8
    assert window.set_history_limit.value() == 20
    assert window.set_history_days.value() == 0
    assert window.set_dl_conn.value() == 8
