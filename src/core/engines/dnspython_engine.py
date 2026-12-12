"""dnspython DNS 探测：EDNS、TC->TCP、DoH 与 IPv6 名称服务器。

内置实现继续保留在 `core.dns_optimizer`，两者返回同一套字段，
设置页可以在 auto/dnspython/builtin 之间切换。
"""

import secrets
import time

from core.net_quality import summarize

from .registry import Provider, register
from .types import DNS, EngineInfo, EngineUnavailable

QUERY_TIMEOUT = 2.0


def _require_dns():
    try:
        import dns.exception  # noqa: F401
        import dns.message  # noqa: F401
        import dns.query  # noqa: F401
        import dns.rcode  # noqa: F401
        import dns.rdatatype  # noqa: F401
    except ImportError as exc:
        raise EngineUnavailable("未安装 dnspython") from exc


def _query_once(server, domain, cancel=None):
    """返回 (latency_ms, error)。

    UDP 响应被截断时自动走 TCP；事务 ID 或 question 不匹配视为失败，
    避免把伪造/错位的 UDP 包当成成功样本。
    """
    import dns.exception
    import dns.message
    import dns.query
    import dns.rcode
    import dns.rdatatype

    if cancel is not None and cancel.is_set():
        return None, "cancelled"
    query = dns.message.make_query(
        domain, dns.rdatatype.A, use_edns=0, payload=1232)
    started = time.perf_counter()
    try:
        try:
            response = dns.query.udp(
                query, server, timeout=QUERY_TIMEOUT,
                raise_on_truncation=True)
        except dns.message.Truncated:
            response = dns.query.tcp(
                query, server, timeout=QUERY_TIMEOUT)
    except dns.exception.Timeout:
        return None, "timeout"
    except OSError as exc:
        return None, str(exc)
    latency = (time.perf_counter() - started) * 1000.0
    if response.id != query.id:
        return None, "事务 ID 不匹配"
    if response.rcode() not in (dns.rcode.NOERROR, dns.rcode.NXDOMAIN):
        return None, f"rcode={response.rcode()}"
    return latency, ""


def query_stats(server, rounds=3, hot_domain="www.baidu.com", cancel=None):
    _require_dns()
    rounds = max(1, int(rounds))
    hot, cold = [], []
    sent = 0
    timeouts = 0
    for _ in range(rounds):
        if cancel is not None and cancel.is_set():
            break
        cold_domain = f"{secrets.token_hex(3)}.{hot_domain}"
        for domain, bucket in ((hot_domain, hot), (cold_domain, cold)):
            sent += 1
            latency, error = _query_once(server, domain, cancel=cancel)
            if latency is None:
                timeouts += 1
                if error == "cancelled":
                    break
            else:
                bucket.append(latency)
    samples = hot + cold
    stats = summarize(samples, sent=sent or rounds * 2)
    result = {
        "ip": server,
        "latency": stats.p50,
        "p50": stats.p50,
        "p95": stats.p95,
        "jitter_ms": stats.jitter,
        "hot_ms": round(sum(hot) / len(hot), 1) if hot else None,
        "cold_ms": round(sum(cold) / len(cold), 1) if cold else None,
        "timeout_rate": round(timeouts / max(1, sent) * 100.0, 1),
        "samples": stats.count,
        "rounds": rounds,
        "success": stats.count > 0,
    }
    if not result["success"]:
        result["error"] = "全部查询超时或解析失败"
    return result


def verify_doh(url, domain="www.baidu.com", timeout=2.5):
    try:
        _require_dns()
    except EngineUnavailable as exc:
        return {"ok": False, "latency": 0.0, "url": url, "error": str(exc)}
    import dns.message
    import dns.query
    import dns.rcode
    import dns.rdatatype

    started = time.perf_counter()
    try:
        query = dns.message.make_query(
            domain, dns.rdatatype.A, use_edns=0)
        # dnspython 2.8 的 DEFAULT 会尝试 HTTP/3；没有 aioquic 时直接报错。
        # DoH 用 HTTP/1.1 即可，兼容性最好。
        kwargs = {}
        versions = getattr(dns.query, "HTTPVersion", None)
        if versions is not None and hasattr(versions, "HTTP_1"):
            kwargs["http_version"] = versions.HTTP_1
        response = dns.query.https(query, url, timeout=timeout, **kwargs)
        latency = (time.perf_counter() - started) * 1000.0
        ok = (response.id == query.id
              and response.rcode() in (dns.rcode.NOERROR,
                                       dns.rcode.NXDOMAIN))
        return {"ok": bool(ok), "latency": round(latency, 1), "url": url}
    except Exception as exc:  # noqa: BLE001 - 返回给 UI 的可读错误
        text = (str(exc) or type(exc).__name__).lower()
        # dnspython 的 DoH 依赖 httpx；缺失时让调用方回退内置 HTTPS 实现。
        if "httpx" in text or "http3" in text or "http/3" in text:
            raise EngineUnavailable(str(exc)) from exc
        return {"ok": False, "latency": 0.0, "url": url,
                "error": str(exc) or type(exc).__name__}


class DNSAdapter:
    def query_stats(self, server, rounds=3, hot_domain="www.baidu.com",
                    cancel=None):
        return query_stats(server, rounds=rounds, hot_domain=hot_domain,
                           cancel=cancel)

    def verify_doh(self, url, domain="www.baidu.com", timeout=2.5):
        return verify_doh(url, domain=domain, timeout=timeout)


class DnspythonProvider(Provider):
    info = EngineInfo(
        id="dnspython", capability=DNS, name="dnspython",
        origin="bundled", license="ISC", source_url="https://www.dnspython.org/")

    def available(self):
        try:
            import dns
        except ImportError:
            return False, "未安装"
        version = str(getattr(dns, "__version__", "") or "")
        self.info = EngineInfo(
            id="dnspython", capability=DNS, name="dnspython",
            version=version, origin="bundled", license="ISC",
            source_url="https://www.dnspython.org/")
        return True, ""

    def create(self, **_kw):
        return DNSAdapter()


register(DnspythonProvider())
