"""Wi-Fi 页状态：优先展示系统快照，检测失败不再伪装成「未连接」。"""

import time

from core.net_snapshot import Snapshot


def _wifi_snapshot(**kwargs):
    base = dict(
        kind="wifi", ssid="Home_5G", band="5G", channel=149,
        signal_pct=82, rx_rate=1200, tx_rate=1200,
        radio="802.11ax", radio_label="Wi-Fi 6",
        ipv4="192.168.1.20", online=True, captured_at=time.time())
    base.update(kwargs)
    return Snapshot(**base)


def test_wifi_page_hydrates_from_system_snapshot(window):
    window.state.set_snapshot(_wifi_snapshot())
    window._switch_page("wifi")
    window._hydrate_from_snapshot()

    assert window.wifi_ssid_value.text() == "Home_5G"
    assert window.wifi_signal_value.text() == "82"
    assert "5G" in window.wifi_band_label.text()
    assert "149" in window.wifi_channel_label.text()
    assert window.wifi_head._title_text.startswith("已连接")


def test_wifi_page_explains_ethernet_without_claiming_detection(window):
    window.state.set_snapshot(Snapshot(
        kind="ethernet", ipv4="192.168.1.20", online=True,
        captured_at=time.time()))
    window._switch_page("wifi")
    window._hydrate_from_snapshot()

    assert window.wifi_ssid_value.text() == "未连接 Wi-Fi"
    assert window.wifi_link_meta.text() == "当前使用有线网络"
    assert window.wifi_head._title_text == "当前使用有线网络"


def test_wifi_check_failure_does_not_render_as_disconnected(window):
    window.state.set_snapshot(_wifi_snapshot())
    window._switch_page("wifi")
    window._hydrate_from_snapshot()
    window._on_wifi_finished({
        "success": False, "connected": False, "error": "WLAN 服务异常"})

    assert window.wifi_head._title_text == "Wi-Fi 检测失败"
    # 仍保留快照中的真实连接信息
    assert window.wifi_ssid_value.text() == "Home_5G"
    assert "WLAN 服务异常" in window.wifi_advice_label.text()


def test_wifi_scan_cancelled_shows_cancelled(window):
    class Worker:
        was_cancelled = True

    window._wifi_scan_worker = Worker()
    window._on_wifi_scan_finished(None)
    assert window.wifi_nearby_note.text() == "已取消"
    assert window._wifi_scan_worker is None
