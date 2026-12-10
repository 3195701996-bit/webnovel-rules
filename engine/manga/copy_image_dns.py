"""Fetch Copy's public image CDN over a verified numeric connection on synthetic DNS networks."""
from io import BytesIO
import os
import ipaddress
import re
import socket
from threading import Lock
from time import monotonic
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import requests
import urllib3

from .. import netproxy
from ..urlsec import ip_is_public
from .base import MangaError

_CDN_SHARD = re.compile(r"s[a-z]\.mangafunb\.fun")
_BENCHMARK_NETWORKS = (ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("2001:2::/48"))
_cache = {}
_lock = Lock()


def _addresses(host, timeout, proxy):
    with _lock:
        saved = _cache.get(host)
        if saved and saved[0] > monotonic():
            return saved[1]
    params = {"name": host, "type": "A", "edns_client_subnet": "0.0.0.0/0"}
    with requests.get("https://dns.google/resolve", params=params, timeout=min(timeout, 8),
                      proxies={"https": proxy} if proxy else {}, allow_redirects=False) as response:
        if response.status_code != 200:
            raise MangaError("图片域名的公网解析服务暂不可用")
        result = response.json()
    records = [r for r in result.get("Answer", []) if r.get("type") == 1]
    ips = [str(ipaddress.IPv4Address(r["data"])) for r in records]
    if result.get("Status") != 0 or not ips or not all(ip_is_public(ip) for ip in ips):
        raise MangaError("图片服务没有可验证的公网地址")
    ttl = min(120, *(max(0, int(r.get("TTL", 0))) for r in records))
    with _lock:
        _cache[host] = (monotonic() + ttl, ips)
    return ips


def fetch_if_synthetic(url, headers, timeout, check_cancelled, *, read_body=None):
    if os.environ.get("WR_PROFILE", "").strip().lower() == "mobile":
        return None
    target = urlsplit(url)
    host = target.hostname
    if (not _CDN_SHARD.fullmatch(host or "") or target.scheme != "https" or target.netloc.lower() != host
            or target.fragment):
        return None
    try:
        local = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return None
    if not local or not all(any(ipaddress.ip_address(row[4][0]) in net for net in _BENCHMARK_NETWORKS) for row in local):
        return None
    check_cancelled()
    proxy = netproxy.current_proxy() or requests.utils.select_proxy(url, requests.utils.get_environ_proxies(url))
    ips = _addresses(host, timeout, proxy)
    options = dict(assert_hostname=host, server_hostname=host, cert_reqs="CERT_REQUIRED",
                   ca_certs=requests.certs.where())
    supplied = {k: v for k, v in headers.items() if k.lower() in {"referer", "user-agent", "accept"}}
    supplied["Host"] = host
    if read_body is not None:
        supplied["Accept-Encoding"] = "identity"
    if proxy:
        if urlsplit(proxy).scheme not in ("http", "https"):
            raise MangaError("当前代理不支持向已核验的公网图片地址建立 HTTPS 隧道")
        auth = requests.utils.get_auth_from_url(proxy)
        proxy_headers = urllib3.make_headers(proxy_basic_auth=":".join(auth)) if auth[0] else None
        manager = urllib3.ProxyManager(proxy, proxy_headers=proxy_headers, **options)
    else:
        manager = urllib3.PoolManager(**options)
    with manager as pool:
        for i, ip in enumerate(ips):
            check_cancelled()
            pinned = urlunsplit(("https", ip, target.path, target.query, ""))
            try:
                with pool.urlopen("GET", pinned, headers=supplied, preload_content=False,
                                     redirect=False, retries=False, timeout=timeout) as response:
                    if response.status != 200:
                        raise MangaError(f"图片服务返回 HTTP {response.status}")
                    if read_body is not None:
                        data = read_body(response, response.headers, check_cancelled)
                        return SimpleNamespace(status_code=200, headers=response.headers, content=data)
                    with BytesIO() as body:
                        for chunk in response.stream(65536):
                            check_cancelled()
                            if body.tell() + len(chunk) > 64 * 1024 * 1024:
                                raise MangaError("单张图片超过 64 MiB")
                            body.write(chunk)
                        return SimpleNamespace(status_code=200, headers=response.headers, content=body.getvalue())
            except urllib3.exceptions.HTTPError:
                if i + 1 == len(ips):
                    raise
