"""页面把真实结果写回界面的关键路径（不弹模态框）。"""


def _block_publish(window, monkeypatch):
    monkeypatch.setattr(window.state, "publish",
                        lambda *args, **kwargs: None)


def test_speed_results_update_labels_and_history(app, window, monkeypatch):
    saved = []

    def save(kind, data):
        saved.append({"timestamp": "2026-11-17 12:00:00", "result": data})
        return True

    monkeypatch.setattr(window.cache, "save_result", save)
    monkeypatch.setattr(window.cache, "get_history",
                        lambda kind: saved if kind == "speed" else [])
    results = {
        "download": {"success": True, "speed_mbps": 123.4},
        "upload": {"success": True, "speed_mbps": 42.0},
        "ping": {"success": True, "avg_latency": 18, "p95": 25,
                 "jitter_ms": 2.1, "loss_rate": 0.0},
    }
    window._on_speed_finished(results)
    app.processEvents()
    assert window.download_value.text() == "123.4"
    assert window.upload_value.text() == "42.0"
    assert window.ping_value.text() == "18"
    assert window.speed_hist_bars._values
    assert window.speed_state_pill.text() == "测试完成"


def test_dns_results_replace_placeholders(app, window, monkeypatch):
    _block_publish(window, monkeypatch)
    window._dns_current = ["192.168.1.1"]
    results = [
        {"name": "阿里DNS", "ip": "223.5.5.5", "success": True,
         "p50": 8, "p95": 9, "latency": 9, "doh_ok": True},
        {"name": "谷歌DNS", "ip": "8.8.8.8", "success": True,
         "p50": 50, "p95": 55, "latency": 55, "doh_ok": True},
    ]
    window._on_dns_finished(results)
    app.processEvents()
    assert window.dns_rec_ip_label.text() == "223.5.5.5"
    assert window.dns_apply_top_btn.isEnabled() is True
    assert window.dns_doh_value.text() == "支持 DoH"


def test_wifi_scan_updates_real_rows(app, window):
    result = {
        "success": True,
        "networks": [
            {"ssid": "Home", "signal": 82, "channel": 149,
             "connected": True, "auth": "WPA2"},
            {"ssid": "Neighbor", "signal": 55, "channel": 149,
             "connected": False, "auth": "WPA3"},
        ],
        "advice": ["5G 信道 149 有 1 个强干扰源"],
    }
    window._on_wifi_scan_finished(result)
    app.processEvents()
    assert window.wifi_nearby_note.text() == "2 FOUND"
    assert window.wifi_recommend_action.isEnabled() is True
    assert window._wifi_inter_labels["5 GHz 邻居"].text() == "2 个"


def test_devices_scan_updates_real_rows(app, window):
    devices = [
        {"name": "MyPC", "ip": "192.168.1.8", "mac": "aa:bb:cc:dd:ee:ff",
         "online": True, "self": True},
        {"name": "未知设备", "ip": "192.168.1.9", "mac": "11:22:33:44:55:66",
         "online": False, "unknown": True},
    ]
    window._on_devices_scanned(devices)
    app.processEvents()
    assert window.dev_stat_labels["online"].text() == "1"
    assert window.dev_stat_labels["unknown"].text() == "1"
    assert window.dev_unknown_title.text() == "发现 1 台未知设备"
    assert window.dev_last_scan.text().startswith("LAST SCAN ")


class _FinishedWorker:
    """已完成的后台任务替身：只提供页面收尾需要读取的状态。"""

    def __init__(self, error="", cancelled=False):
        self.error_message = error
        self.was_cancelled = cancelled

    def isRunning(self):
        return False


def test_diagnose_cancel_resets_all_running_labels(app, window):
    window._diag_worker = _FinishedWorker(cancelled=True)
    window._on_diag_finished(None)
    app.processEvents()
    assert window.diag_result_pill.text() == "已取消"
    assert window.diag_export_btn.isEnabled() is False
    assert "重新开始" in window.diag_recommend_label.text()
    assert "正在扫描" not in window.diag_head._title_text


def test_diagnose_failure_shows_error_and_disables_export(app, window):
    window._diag_worker = _FinishedWorker(error="socket timeout")
    window._on_diag_finished(None)
    app.processEvents()
    assert window.diag_result_pill.text() == "诊断失败"
    assert "socket timeout" in window.diag_summary_text.text()
    assert window.diag_export_btn.isEnabled() is False


def test_repair_cancel_resets_summary_and_scope(app, window):
    window._repair_scope = ["刷新DNS缓存"]
    window._repair_auto_verify = True
    window._repair_worker = _FinishedWorker(cancelled=True)
    window._on_repair_finished(None)
    app.processEvents()
    assert "取消" in window.repair_summary_text.text()
    assert window.repair_head._title_text == "修复已取消"
    assert window._repair_scope is None
    assert window._repair_auto_verify is False


def test_dns_failure_resets_stale_values(app, window):
    window._dns_test_worker = _FinishedWorker(error="dns timeout")
    window._on_dns_finished(None)
    app.processEvents()
    assert window.dns_compare_pill.text() == "测试失败"
    assert window.dns_rec_ip_label.text() == "尚未测试"
    assert window.dns_btn.isEnabled() is True
    assert window.dns_restore_btn.isEnabled() is True


def test_devices_failure_keeps_old_rows(app, window):
    window._devices = [{"name": "Old", "ip": "192.168.1.2"}]
    window._last_scan_at = None
    window._dev_worker = _FinishedWorker(error="scan failed")
    window._on_devices_scanned(None)
    app.processEvents()
    # 失败不应清空上一次的真实列表，只更新状态文案
    assert window._devices == [{"name": "Old", "ip": "192.168.1.2"}]
    assert window.dev_last_scan.text() == "LAST SCAN --:--"
    assert window.dev_head._title_text.startswith("扫描未完成")
