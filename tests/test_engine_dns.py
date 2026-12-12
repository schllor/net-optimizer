"""dnspython 适配器：EDNS/TC 回退、失败统计与 DoH。"""

import pytest

dns = pytest.importorskip("dns")
import dns.message  # noqa: E402
import dns.query  # noqa: E402

from core.engines import dnspython_engine as de  # noqa: E402


class _Response:
    def __init__(self, query, rcode=0):
        self.id = query.id
        self._rcode = rcode

    def rcode(self):
        return self._rcode


def test_query_stats_reports_samples(monkeypatch):
    monkeypatch.setattr(
        dns.query, "udp", lambda query, *_a, **_k: _Response(query))
    result = de.query_stats("223.5.5.5", rounds=1)
    assert result["success"] is True
    assert result["samples"] == 2
    assert result["timeout_rate"] == 0.0
    assert result["p50"] >= 0.0
    assert result["rounds"] == 1


def test_query_stats_counts_timeouts(monkeypatch):
    def timeout(*_a, **_k):
        raise dns.exception.Timeout()

    monkeypatch.setattr(dns.query, "udp", timeout)
    result = de.query_stats("223.5.5.5", rounds=1)
    assert result["success"] is False
    assert result["samples"] == 0
    assert result["timeout_rate"] == 100.0


def test_truncated_udp_falls_back_to_tcp(monkeypatch):
    def truncated(*_a, **_k):
        raise dns.message.Truncated

    monkeypatch.setattr(dns.query, "udp", truncated)
    monkeypatch.setattr(
        dns.query, "tcp", lambda query, *_a, **_k: _Response(query))
    result = de.query_stats("1.1.1.1", rounds=1)
    assert result["success"] is True
    assert result["samples"] == 2


def test_doh_verification(monkeypatch):
    monkeypatch.setattr(
        dns.query, "https", lambda query, *_a, **_k: _Response(query))
    result = de.verify_doh("https://dns.example/dns-query")
    assert result["ok"] is True
    assert result["latency"] >= 0.0
    assert result["url"] == "https://dns.example/dns-query"


def test_doh_missing_httpx_signals_fallback(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError(
            "DNS over HTTPS (DOH) was requested but the httpx module "
            "is not available")

    monkeypatch.setattr(dns.query, "https", boom)
    from core.engines.types import EngineUnavailable

    with pytest.raises(EngineUnavailable):
        de.verify_doh("https://dns.example/dns-query")


def test_provider_reports_available():
    provider = de.DnspythonProvider()
    ok, reason = provider.available()
    assert ok is True
    assert reason == ""


def test_dns_optimizer_delegates_to_external_provider(monkeypatch):
    from core.dns_optimizer import DNSOptimizer

    class Fake:
        def query_stats(self, server, rounds=3, hot_domain="", cancel=None):
            return {"ip": server, "success": True, "delegated": True}

    monkeypatch.setattr(
        "core.engines.dns_provider", lambda settings=None: Fake())
    result = DNSOptimizer().query_stats("223.5.5.5", rounds=1)
    assert result["delegated"] is True
    assert result["success"] is True


def test_dns_provider_returns_adapter(monkeypatch):
    monkeypatch.delenv("NETHELPER_ENGINES", raising=False)
    from core.engines import dns_provider

    class AutoSettings:
        def get(self, _key, default=None):
            return "auto"

    provider = dns_provider(settings=AutoSettings())
    assert provider is not None, "dnspython 已安装时应返回适配器"
    assert hasattr(provider, "query_stats")
    assert hasattr(provider, "verify_doh")
