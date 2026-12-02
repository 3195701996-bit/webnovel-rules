from contextlib import contextmanager
from html import escape
from io import BytesIO

import pytest
from engine import opds
from test_book_transfer import libraries as libraries

BASE = "https://serial.example/book/atlas/"
API = "/api/chapter-ranges"
DRAFT = {"start_url": BASE + "b", "end_url": BASE + "d", "title": "测绘日志"}


def page(title, text, *, following="", paging=""):
    nav = (f'<a href="{escape(paging)}">下一页</a>' if paging else "")
    nav += (f'<a href="{escape(following)}">下一章</a>' if following else "")
    return (f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1><p>{text}</p></article>"
            f'<aside><a href="https://other.example/recommend">下一章</a></aside><nav>{nav}</nav></body></html>')


@pytest.fixture
def serial(monkeypatch):
    pages = {"b": page("乙", "河口水位。", following="c"), "c": page("丙", "沿岸起雾。", paging="c2"),
             "c2": page("丙续页", "雾后见桥。", following="d"), "d": page("丁", "抵达北港。", following="e")}
    calls = []
    @contextmanager
    def resource(url, *args, validate_url, **kwargs):
        validate_url(url)
        calls.append(url)
        assert url.startswith(BASE)
        key = url[len(BASE):]
        value = pages[key]
        final, body = value if isinstance(value, tuple) else (url, value)
        validate_url(final)
        yield final, "text/html; charset=utf-8", BytesIO(body.encode())
    monkeypatch.setattr(opds, "resource", resource)
    return pages, calls


def test_preview_confirm_and_reread_entire_range_offline(libraries, serial):
    client, use = libraries
    root = use("range-api")
    pages, calls = serial
    draft = client.post(API + "/preview", json=DRAFT).json
    assert draft["complete"] and [c["title"] for c in draft["book"]["chapters"]] == ["乙", "丙", "丁"]
    assert calls == [BASE + name for name in ("b", "c", "c2", "d")]
    assert draft["book"]["chapters"][1]["text"] == "沿岸起雾。\n\n雾后见桥。"
    assert not list((root / "books").glob("local_*"))
    pages.clear()
    response = client.post(API, json=draft)
    assert response.status_code == 201, response.json
    key = response.json["key"]
    assert client.get("/api/books/" + key).json["name"] == "测绘日志"
    for i, passage in enumerate(("河口水位。", "雾后见桥。", "抵达北港。"), 1):
        assert passage in client.get(f"/api/books/{key}/chapter/{i}").json["content"]
    repeated = client.post(API, json=draft)
    assert repeated.status_code == 200 and repeated.json["key"] == key
    draft["book"]["chapters"][0]["text"] = "修改过的预览"
    assert client.post(API, json=draft).status_code == 409


@pytest.mark.parametrize("after,reason", [("b", "已经读取"), ("../elsewhere/c", "作品"), ("", "下一章"),
                                            ("https://other.example/book/atlas/3", "作品")])
def test_navigation_stops_before_wrong_or_repeated_page(libraries, serial, after, reason):
    client, use = libraries
    root = use("range-stop")
    pages, calls = serial
    pages["c2"] = page("丙续页", "雾后见桥。", following=after)
    draft = client.post(API + "/preview", json=DRAFT).json
    assert not draft["complete"] and reason in draft["reason"] and "尚未抵达末章" in draft["reason"]
    assert calls == [BASE + name for name in ("b", "c", "c2")]
    assert client.post(API, json=draft).status_code == 409
    assert not list((root / "books").glob("local_*"))


def test_redirect_out_of_work_and_incomplete_page_never_published(libraries, serial):
    client, use = libraries
    use("range-redirect")
    pages, _ = serial
    pages["c2"] = ("https://other.example/chapter2", page("无关章节", "其他"))
    draft = client.post(API + "/preview", json=DRAFT).json
    assert not draft["complete"] and [r["title"] for r in draft["book"]["chapters"]] == ["乙"]
    pages["c"] = page("丙", "起雾。", paging="c")
    draft = client.post(API + "/preview", json=DRAFT).json
    assert not draft["complete"] and [r["title"] for r in draft["book"]["chapters"]] == ["乙"]


def test_changed_work_metadata_rejects_neighbor_serial(libraries, serial):
    client, use = libraries
    use("range-work")
    pages, _ = serial
    for key, title in (("b", "测绘原书"), ("c", "站内另一部")):
        pages[key] = pages[key].replace("<head>", f'<head><meta property="og:novel:book_name" content="{title}">')
    draft = client.post(API + "/preview", json=DRAFT).json
    assert not draft["complete"] and "作品名称已改变" in draft["reason"]
    assert [r["title"] for r in draft["book"]["chapters"]] == ["乙"]
