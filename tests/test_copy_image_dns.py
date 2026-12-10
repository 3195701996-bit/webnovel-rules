from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from engine.manga import copy_image_dns as route
from engine.manga.base import MangaError

URL = "https://sq.mangafunb.fun/pages/0.jpg?key=private"


def addresses(*ips):
    return [(2, 1, 6, "", (ip, 443)) for ip in ips]


def test_normal_and_unrelated_targets_do_not_use_external_lookup(monkeypatch):
    monkeypatch.setattr(route, "_addresses", lambda *args: pytest.fail("unexpected lookup"))
    for url in ("http://sq.mangafunb.fun/x", "https://sq.mangafunb.fun:444/x",
                "https://x@sq.mangafunb.fun/x", "https://other.invalid/x",
                "https://ss.mangafunb.fun.evil.invalid/x", "https://admin.mangafunb.fun/x"):
        assert route.fetch_if_synthetic(url, {}, 1, lambda: None) is None
    for ips in (["8.8.8.8"], ["198.18.1.50", "127.0.0.1"], ["192.168.1.1"]):
        monkeypatch.setattr(route.socket, "getaddrinfo", lambda *args, **kw: addresses(*ips))
        assert route.fetch_if_synthetic(URL, {}, 1, lambda: None) is None


@pytest.mark.parametrize("answer", [[], ["192.168.1.1"], ["8.8.8.8", "198.18.0.1"]])
def test_independent_dns_answer_must_be_entirely_public(answer, monkeypatch):
    monkeypatch.setattr(route, "_cache", {})
    def resolver(url, params, **kw):
        assert params["name"] == "sq.mangafunb.fun" and "private" not in str(params)
        assert not kw["allow_redirects"]
        return nullcontext(SimpleNamespace(status_code=200, json=lambda: {"Status": 0, "Answer": [
            {"type": 1, "data": ip, "TTL": 60} for ip in answer]}))
    monkeypatch.setattr(route.requests, "get", resolver)
    with pytest.raises(MangaError):
        route._addresses("sq.mangafunb.fun", 1, None)


@pytest.mark.parametrize("shard", ["sa", "sj", "sq", "ss", "sy"])
def test_tls_host_numeric_tunnel_and_redirect_refusal(monkeypatch, shard):
    host = shard + ".mangafunb.fun"
    monkeypatch.setattr(route.socket, "getaddrinfo", lambda *a, **kw: addresses("198.18.1.50", "2001:2::e8"))
    monkeypatch.setattr(route, "_addresses", lambda *a: ["8.8.8.8"])
    monkeypatch.setattr(route.netproxy, "current_proxy", lambda: "http://localhost:7890")
    def get(method, dest, headers, **kw):
        assert dest == "https://8.8.8.8/pages/0.jpg?key=private"
        assert headers == {"Host": host}
        assert not kw["redirect"] and not kw["retries"]
        return nullcontext(SimpleNamespace(status=302))
    def manager(proxy, **kw):
        assert proxy == "http://localhost:7890"
        assert kw["assert_hostname"] == kw["server_hostname"] == host
        assert kw["cert_reqs"] == "CERT_REQUIRED"
        return nullcontext(SimpleNamespace(urlopen=get))
    monkeypatch.setattr(route.urllib3, "ProxyManager", manager)
    with pytest.raises(MangaError, match="HTTP 302"):
        route.fetch_if_synthetic(URL.replace("sq.mangafunb.fun", host), {"Authorization": "ignore"}, 1, lambda: None)


@pytest.mark.parametrize("declared,limit,expected_bytes", [
    (True, 2048, 2048), (True, 1500, 0), (False, 1500, 1500),
])
def test_offline_reserve_measures_synthetic_route_before_saving(
        tmp_path, monkeypatch, declared, limit, expected_bytes):
    from io import BytesIO
    from engine.manga import downloader, reserve_budget
    from urllib3.response import HTTPResponse

    monkeypatch.setenv("WR_PROFILE", "desktop")
    monkeypatch.setattr(downloader, "url_is_public_resolved", lambda _: (False, "synthetic"))
    monkeypatch.setattr(route.socket, "getaddrinfo", lambda *a, **kw: addresses("198.18.0.6"))
    monkeypatch.setattr(route, "_addresses", lambda *args: ["8.8.8.8"])
    monkeypatch.setattr(route.netproxy, "current_proxy", lambda: "http://localhost:7890")
    payload = b"x" * 2048

    def get(method, url, headers, **kwargs):
        assert headers["Accept-Encoding"] == "identity"
        return HTTPResponse(body=BytesIO(payload), status=200, preload_content=False,
                            headers={"Content-Length": str(len(payload))} if declared else {})

    monkeypatch.setattr(route.urllib3, "ProxyManager", lambda *args, **kwargs:
                        nullcontext(SimpleNamespace(urlopen=get)))
    pages = reserve_budget.MeteredPages(SimpleNamespace(key="copymanga"), tmp_path, limit, 0, 0)
    if limit == len(payload):
        assert pages._fetch_page(URL, {}, 1, None).content == payload
    else:
        with pytest.raises(reserve_budget.BudgetStop, match="字节预算"):
            pages._fetch_page(URL, {}, 1, None)
    assert pages.transferred == expected_bytes
