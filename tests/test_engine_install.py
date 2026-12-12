"""引擎安装：清单字段、SHA-256、压缩包边界与原子落盘。"""

import zipfile
from pathlib import Path

import pytest

from core.engines import install as install_mod
from core.engines.locate import sha256_file
from core.engines.types import EngineError, EngineUnavailable


def _make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


def test_install_from_archive_places_exe(tmp_path):
    archive = _make_zip(
        tmp_path / "aria2.zip",
        {"aria2-1.37.0/aria2c.exe": b"fake-exe",
         "aria2-1.37.0/README.txt": b"license"})
    target = install_mod.install_from_archive(
        archive,
        {"id": "aria2", "version": "1.37.0", "exe": "aria2c.exe"},
        dest_root=tmp_path / "engines")
    assert (target / "aria2c.exe").read_bytes() == b"fake-exe"
    assert (target / ".installed.json").is_file()


def test_install_rejects_zip_slip(tmp_path):
    archive = tmp_path / "evil.zip"
    info = zipfile.ZipInfo("../evil.exe")
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(info, b"evil")
    with pytest.raises(EngineError):
        install_mod.install_from_archive(
            archive, {"id": "x", "version": "1", "exe": "evil.exe"},
            dest_root=tmp_path / "engines")


def test_install_requires_pinned_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(install_mod, "managed_root",
                        lambda: tmp_path / "managed")
    entry = {"id": "aria2", "version": "1", "url": "https://example.com/a.zip",
             "sha256": "PENDING", "exe": "aria2c.exe"}
    with pytest.raises(EngineUnavailable):
        install_mod.install("aria2", manifest={"engines": [entry]})


def test_install_verifies_hash_and_removes(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    monkeypatch.setattr(install_mod, "managed_root", lambda: root)
    archive = _make_zip(
        tmp_path / "a.zip", {"aria2c.exe": b"fake-exe", "LICENSE": b"gpl"})
    digest = sha256_file(archive)
    entry = {
        "id": "aria2", "version": "9.9", "url": "https://example.com/a.zip",
        "sha256": digest, "exe": "aria2c.exe",
    }

    def fake_download(_entry, dest, progress_cb=None, cancel=None, **_kw):
        Path(dest).write_bytes(archive.read_bytes())
        if progress_cb:
            progress_cb(100)
        return dest

    monkeypatch.setattr(install_mod, "download", fake_download)
    target = install_mod.install("aria2", manifest={"engines": [entry]})
    assert (target / "aria2c.exe").is_file()
    assert install_mod.installed_version("aria2") == "9.9"
    assert install_mod.remove("aria2") is True
    assert install_mod.installed_version("aria2") == ""


def test_install_hash_mismatch_refuses(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    monkeypatch.setattr(install_mod, "managed_root", lambda: root)
    archive = _make_zip(tmp_path / "a.zip", {"aria2c.exe": b"fake-exe"})
    entry = {
        "id": "aria2", "version": "9.9", "url": "https://example.com/a.zip",
        "sha256": "0" * 64, "exe": "aria2c.exe",
    }

    def fake_download(_entry, dest, progress_cb=None, cancel=None, **_kw):
        Path(dest).write_bytes(archive.read_bytes())
        return dest

    monkeypatch.setattr(install_mod, "download", fake_download)
    with pytest.raises(EngineError):
        install_mod.install("aria2", manifest={"engines": [entry]})


def test_download_rejects_http(tmp_path):
    with pytest.raises(EngineError):
        install_mod.download(
            {"url": "http://example.com/a.zip"}, tmp_path / "a.zip")


def test_download_falls_back_to_curl_on_cert_error(tmp_path, monkeypatch):
    from urllib.error import URLError

    def cert_error(*_args, **_kwargs):
        raise URLError("certificate verify failed")

    def fake_curl(url, dest, progress_cb, cancel):
        Path(dest).write_bytes(b"downloaded")
        if progress_cb:
            progress_cb(100)
        return dest

    monkeypatch.setattr(install_mod, "_download_urllib", cert_error)
    monkeypatch.setattr(install_mod, "_download_curl", fake_curl)
    target = tmp_path / "a.zip"
    install_mod.download({"url": "https://example.com/a.zip"}, target)
    assert target.read_bytes() == b"downloaded"


def test_download_does_not_hide_other_network_errors(tmp_path, monkeypatch):
    from urllib.error import URLError

    def dns_error(*_args, **_kwargs):
        raise URLError("name resolution failed")

    monkeypatch.setattr(install_mod, "_download_urllib", dns_error)
    with pytest.raises(URLError):
        install_mod.download(
            {"url": "https://example.com/a.zip"}, tmp_path / "a.zip")
