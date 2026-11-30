"""镜像探测：排序、取消与缓存。"""

import threading
import time

import pytest

import core.mirror as mirror


@pytest.fixture(autouse=True)
def _clear_cache():
    mirror._CACHE.clear()
    yield
    mirror._CACHE.clear()


def test_probe_sources_sorts_range_and_speed(monkeypatch):
    urls = ["https://a.example/1", "https://b.example/2", "https://c.example/3"]
    monkeypatch.setattr(mirror, "build_mirror_urls", lambda _url: urls)
    speeds = {urls[0]: 1 * 1024 * 1024, urls[1]: 8 * 1024 * 1024,
              urls[2]: 4 * 1024 * 1024}

    def fake_probe(url, timeout, cancel=None):
        return mirror.Source(url, url != urls[2], 1000,
                             speeds[url])

    monkeypatch.setattr(mirror, "_probe_one", fake_probe)
    ranked = mirror.probe_sources("https://example.com/f.zip", use_cache=False)
    assert [s.url for s in ranked] == [urls[1], urls[0], urls[2]]
    assert ranked[-1].supports_range is False


def test_probe_sources_stops_immediately_when_cancelled(monkeypatch):
    urls = ["https://a.example/1", "https://b.example/2"]
    monkeypatch.setattr(mirror, "build_mirror_urls", lambda _url: urls)
    monkeypatch.setattr(
        mirror, "_probe_one", lambda *a, **k: time.sleep(1))
    cancel = threading.Event()
    cancel.set()
    started = time.monotonic()
    ranked = mirror.probe_sources(
        "https://example.com/f.zip", cancel=cancel, use_cache=False)
    assert ranked == []
    assert time.monotonic() - started < 0.5


def test_probe_sources_uses_ttl_cache(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mirror, "build_mirror_urls", lambda url: [url])
    monkeypatch.setattr(
        mirror, "_probe_one",
        lambda url, timeout, cancel=None: (
            calls.append(url) or mirror.Source(url, True, 10, 1024)))

    first = mirror.probe_sources("https://example.com/f.zip")
    second = mirror.probe_sources("https://example.com/f.zip")
    assert first == second
    assert len(calls) == 1


def test_signed_urls_are_not_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mirror, "build_mirror_urls", lambda url: [url])
    monkeypatch.setattr(
        mirror, "_probe_one",
        lambda url, timeout, cancel=None: (
            calls.append(url) or mirror.Source(url, True, 10, 1024)))

    mirror.probe_sources("https://example.com/f.zip?token=1")
    mirror.probe_sources("https://example.com/f.zip?token=2")
    assert len(calls) == 2
