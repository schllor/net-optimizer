"""测速节点：LibreSpeed 协议、Cloudflare 边缘与国内镜像兜底。

方法学参考 LibreSpeed（南京大学、中国科学技术大学测速站同款后端）：

- 下载 ``garbage.php?ckSize=N``：服务端生成 N MB 不可压缩随机数据；
- 上传 ``empty.php``：接受任意 POST body、返回空响应；
- 延迟 ``empty.php``：keep-alive 上反复取空响应，量 TTFB；
- 出口 ``getIP.php?isp=1``：返回 IP 与运营商。

公共节点列表取自 librespeed.org 官方维护的 ``servers.php``（供 CLI /
客户端使用），本地缓存 7 天；列表不可达时回退内置 Cloudflare 与国内镜像，
不影响测速本身。带 PoW / 人机验证的站点（如中科大现网）不在此协议范围内，
用户可自行填写未防护的 LibreSpeed 站点地址。
"""

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .net_quality import USER_AGENT, http_latency, with_cache_buster
from .paths import get_cache_dir

PUBLIC_LIST_URL = "https://librespeed.org/backend-servers/servers.php"
CACHE_TTL_SECONDS = 7 * 24 * 3600
SERVER_CACHE_NAME = "speed_servers.json"

# 无可用 LibreSpeed / Cloudflare 时的国内下载兜底（仅下载，不能测上传）
MIRROR_URLS = (
    "https://cdn.npmmirror.com/binaries/node/v20.11.0/node-v20.11.0-x64.msi",
    "https://registry.npmmirror.com/typescript/-/typescript-5.5.4.tgz",
)

LIBRESPEED_FILES = {
    "dl": "garbage.php",
    "ul": "empty.php",
    "ping": "empty.php",
    "ip": "getIP.php",
}


@dataclass(frozen=True)
class SpeedServer:
    """一个测速节点；URL 都保存为绝对地址。"""

    id: str
    name: str
    kind: str = "librespeed"       # librespeed / cloudflare / mirror
    server: str = ""
    dl_url: str = ""
    ul_url: str = ""
    ping_url: str = ""
    ip_url: str = ""
    sponsor: str = ""

    @property
    def supports_upload(self):
        return bool(self.ul_url)

    @property
    def host(self):
        try:
            return urllib.parse.urlsplit(self.server or self.dl_url).netloc
        except ValueError:
            return ""

    def download_url(self, chunk_mb=50):
        """生成一次下载请求地址（带随机参数避开缓存）。"""
        if not self.dl_url:
            return ""
        if "{bytes}" in self.dl_url:
            url = self.dl_url.format(bytes=int(chunk_mb) * 1024 * 1024)
        elif self.kind == "librespeed":
            sep = "&" if "?" in self.dl_url else "?"
            url = f"{self.dl_url}{sep}ckSize={int(chunk_mb)}"
        else:
            url = self.dl_url
        return with_cache_buster(url)

    def upload_target(self):
        return self.ul_url

    def ping_target(self):
        return with_cache_buster(self.ping_url) if self.ping_url else ""

    def as_dict(self):
        return {
            "id": self.id, "name": self.name, "kind": self.kind,
            "server": self.server, "dlURL": self.dl_url,
            "ulURL": self.ul_url, "pingURL": self.ping_url,
            "getIpURL": self.ip_url, "sponsorName": self.sponsor,
        }


CLOUDFLARE = SpeedServer(
    id="cloudflare",
    name="Cloudflare 全球边缘",
    kind="cloudflare",
    server="https://speed.cloudflare.com",
    dl_url="https://speed.cloudflare.com/__down?bytes={bytes}",
    ul_url="https://speed.cloudflare.com/__up",
    ping_url="https://speed.cloudflare.com/__down?bytes=0",
    ip_url="https://speed.cloudflare.com/meta",
    sponsor="Cloudflare",
)


def _absolute(base, path):
    if not path:
        return ""
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if path.startswith("//"):
        return "https:" + path
    return base.rstrip("/") + "/" + path.lstrip("/")


def _normalize_server(server):
    server = (server or "").strip()
    if server.startswith("//"):
        server = "https:" + server
    elif server and not server.startswith(("http://", "https://")):
        server = "https://" + server
    return server.rstrip("/")


def from_librespeed(item):
    """把一条 cli.json / servers.php 记录转成 SpeedServer。"""
    if not isinstance(item, dict):
        return None
    base = _normalize_server(item.get("server") or "")
    if not base:
        return None
    dl = _absolute(base, item.get("dlURL") or LIBRESPEED_FILES["dl"])
    ul = _absolute(base, item.get("ulURL") or LIBRESPEED_FILES["ul"])
    ping = _absolute(base, item.get("pingURL") or LIBRESPEED_FILES["ping"])
    ip = _absolute(base, item.get("getIpURL") or LIBRESPEED_FILES["ip"])
    return SpeedServer(
        id=str(item.get("id") or base),
        name=str(item.get("name") or urllib.parse.urlsplit(base).netloc),
        kind="librespeed",
        server=base,
        dl_url=dl,
        ul_url=ul,
        ping_url=ping,
        ip_url=ip,
        sponsor=str(item.get("sponsorName") or ""),
    )


def from_base_url(url):
    """用户填写的 LibreSpeed 站点根地址 → SpeedServer。

    允许填根地址、以 ``garbage.php`` 结尾的地址，或带 ``/backend`` 的部署路径。
    """
    base = _normalize_server(url)
    if not base:
        return None
    parts = urllib.parse.urlsplit(base)
    path = parts.path.rstrip("/")
    for suffix in ("/garbage.php", "/empty.php", "/getIP.php"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
            break
    base = urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, path, "", ""))
    return SpeedServer(
        id="custom",
        name=parts.netloc or "自定义节点",
        kind="librespeed",
        server=base,
        dl_url=_absolute(base, LIBRESPEED_FILES["dl"]),
        ul_url=_absolute(base, LIBRESPEED_FILES["ul"]),
        ping_url=_absolute(base, LIBRESPEED_FILES["ping"]),
        ip_url=_absolute(base, LIBRESPEED_FILES["ip"]),
        sponsor="自定义",
    )


def parse_servers_json(data):
    """解析 cli.json / servers.php 的 JSON（list 或 {"servers": [...]}）。"""
    if isinstance(data, dict):
        data = data.get("servers") or data.get("data") or []
    servers = []
    for item in data or []:
        server = from_librespeed(item)
        if server is not None:
            servers.append(server)
    return servers


def _cache_path(cache_dir=None):
    return os.path.join(cache_dir or get_cache_dir(), SERVER_CACHE_NAME)


def _read_cache(cache_dir=None):
    path = _cache_path(cache_dir)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None, 0.0
    if not isinstance(payload, dict):
        return None, 0.0
    servers = parse_servers_json(payload.get("servers") or [])
    try:
        fetched_at = float(payload.get("fetched_at") or 0)
    except (TypeError, ValueError):
        fetched_at = 0.0
    return servers, fetched_at


def _write_cache(servers, cache_dir=None):
    path = _cache_path(cache_dir)
    payload = {
        "fetched_at": time.time(),
        "servers": [server.as_dict() for server in servers],
    }
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def fetch_public_servers(timeout=5.0, force=False, cache_dir=None):
    """取公共 LibreSpeed 节点；失败时返回缓存（可能为空），绝不抛错。"""
    cached, fetched_at = _read_cache(cache_dir)
    fresh = cached and (time.time() - fetched_at) < CACHE_TTL_SECONDS
    if fresh and not force:
        return list(cached)
    request = urllib.request.Request(
        PUBLIC_LIST_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(512 * 1024)
        servers = parse_servers_json(json.loads(raw.decode("utf-8")))
        if servers:
            _write_cache(servers, cache_dir)
            return servers
    except (urllib.error.URLError, OSError, ValueError, UnicodeDecodeError):
        pass
    return list(cached or [])


def parse_custom(text, timeout=5.0):
    """把用户输入（根地址 / cli.json 地址 / 粘贴的 JSON）解析为节点列表。"""
    text = (text or "").strip()
    if not text:
        return []
    if text.startswith("[") or text.startswith("{"):
        try:
            return parse_servers_json(json.loads(text))
        except ValueError:
            return []
    lowered = text.lower()
    if lowered.startswith(("http://", "https://")) and lowered.endswith(".json"):
        request = urllib.request.Request(
            text, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return parse_servers_json(
                    json.loads(response.read(256 * 1024).decode("utf-8")))
        except (urllib.error.URLError, OSError, ValueError,
                UnicodeDecodeError):
            return []
    server = from_base_url(text)
    return [server] if server is not None else []


def builtin_servers():
    return [CLOUDFLARE]


def candidates(mode="auto", custom_text="", cache_dir=None, timeout=5.0):
    """按设置返回候选节点：自定义优先，否则内置 + 公共列表。"""
    if mode == "custom":
        custom = parse_custom(custom_text, timeout=timeout)
        if custom:
            return custom
    servers = list(builtin_servers())
    servers.extend(fetch_public_servers(
        timeout=timeout, cache_dir=cache_dir))
    return _dedupe(servers)


def _dedupe(servers):
    seen = set()
    result = []
    for server in servers or []:
        key = (server.server or server.dl_url).rstrip("/").lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(server)
    return result


@dataclass
class ProbeResult:
    server: SpeedServer
    latency_ms: float = 0.0
    samples: int = 0
    ok: bool = False

    @property
    def label(self):
        return self.server.name


def probe_server(server, samples=3, timeout=1.5, cancel=None):
    """测一个节点的 HTTP 延迟；失败时 ok=False，不抛错。"""
    target = server.ping_target()
    if not target:
        return ProbeResult(server)
    try:
        result = http_latency(
            target, samples=samples, timeout=timeout, cancel=cancel)
    except Exception:  # noqa: BLE001 - 探测失败只影响排名
        return ProbeResult(server)
    stats = result["stats"]
    ok = bool(result["success"] and stats.count > 0)
    return ProbeResult(
        server=server,
        latency_ms=float(stats.p50) if ok else 0.0,
        samples=int(stats.count),
        ok=ok,
    )


def probe_servers(servers, samples=3, timeout=1.5, cancel=None, limit=12):
    """并发探测节点并按 P50 升序返回；失败节点排在最后。"""
    targets = _dedupe(servers)[: max(1, int(limit))]
    if not targets:
        return []
    workers = min(8, len(targets))
    results = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(probe_server, server, samples, timeout, cancel)
            for server in targets
        ]
        for future in futures:
            try:
                results.append(future.result())
            except Exception:  # noqa: BLE001
                continue
    results.sort(key=lambda item: (not item.ok, item.latency_ms))
    return results


def pick_best(probes, require_upload=True):
    """挑出可用的最快节点；没有可用节点时返回 None。"""
    for probe in probes or []:
        if not probe.ok:
            continue
        if require_upload and not probe.server.supports_upload:
            continue
        return probe
    return None


def select_server(mode="auto", custom_text="", status_callback=None,
                  cancel=None, cache_dir=None):
    """完整选点：构造候选 → 并发探测 → 返回 (最优节点, 全部探测结果)。

    无可用节点时回退 Cloudflare；它仍不可用则由测速阶段报错。
    """
    servers = candidates(mode=mode, custom_text=custom_text,
                         cache_dir=cache_dir)
    if status_callback:
        status_callback(f"正在探测 {len(servers)} 个测速节点...")
    probes = probe_servers(servers, cancel=cancel)
    best = pick_best(probes)
    if best is None:
        return CLOUDFLARE, probes
    return best.server, probes


def _direct_opener():
    """不走系统代理的 opener：测速结果不应被代理/VPN 环境变量污染。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch_ip_info(server, timeout=5.0):
    """读取出口 IP / 运营商 / 机房；失败返回空字典。"""
    if server is None or not server.ip_url:
        return {}
    url = server.ip_url
    if server.kind == "librespeed" and "isp=" not in url:
        url += ("&" if "?" in url else "?") + "isp=1"
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain"}
    if server.kind == "cloudflare":
        headers["Referer"] = "https://speed.cloudflare.com/"
    request = urllib.request.Request(url, headers=headers)
    try:
        with _direct_opener().open(request, timeout=timeout) as response:
            raw = response.read(64 * 1024)
    except (urllib.error.URLError, OSError, ValueError):
        return {}
    text = raw.decode("utf-8", "replace").strip()
    info = {}
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        if server.kind == "cloudflare":
            colo = payload.get("colo") or {}
            if isinstance(colo, dict):
                info["colo"] = str(colo.get("iata") or colo.get("city") or "")
            info["ip"] = str(payload.get("clientIp") or "")
            info["isp"] = str(payload.get("asOrganization") or "")
        else:
            info["ip"] = str(
                payload.get("ip") or payload.get("processedString") or "")
            info["isp"] = str(
                payload.get("processedString") or payload.get("isp") or "")
    elif text and len(text) <= 64:
        info["ip"] = text
    return {key: value for key, value in info.items() if value}
