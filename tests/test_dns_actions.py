"""DNS 页动作区与失败状态回归。"""


def test_dns_test_button_is_in_page_header(window):
    assert window.dns_test_btn.text() == "测试 DNS"
    assert window.dns_btn is window.dns_test_btn
    assert not hasattr(window, "dns_progress")
    assert window.dns_head.desc_label is None
    assert "测试 DNS" in window.dns_head._title_label.toolTip()


def test_dns_write_failure_keeps_error_status(window, monkeypatch):
    import ui.pages.dns as dns_mod

    monkeypatch.setattr(dns_mod.QMessageBox, "warning",
                        lambda *a, **k: None)
    monkeypatch.setattr(dns_mod.QMessageBox, "information",
                        lambda *a, **k: None)
    window._on_dns_set_finished((False, "权限不足"))
    assert "权限不足" in window.status_bar.text()
    window._on_dns_restore_finished((False, "服务未启动"))
    assert "服务未启动" in window.status_bar.text()


def test_dns_progress_only_updates_text(window):
    window._on_dns_progress(45, "223.5.5.5")
    assert "223.5.5.5" in window.dns_progress_label.text()
    assert "45" in window.dns_progress_label.text()
