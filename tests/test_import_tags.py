from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3

import pytest
import test_book_transfer
from test_manga_read_lists import comic


transfer_libraries = test_book_transfer.libraries
API = "/api/import-tag-rules"


@pytest.fixture
def shelf(transfer_libraries):
    client, use = transfer_libraries
    return client, use("tag-library")


def ref(kind, key, source=""):
    return dict(kind=kind, key=key, source=source)


def upload(client, name="海图", content="海图正文。"):
    res = client.post(
        "/api/books/import", query_string={"filename": name + ".txt"}, data=content.encode()
    )
    assert res.status_code in (200, 201), res.json
    return ref("novel", res.json["key"])


def labels(client, work):
    return client.get("/api/work-tags", query_string=work).json


def manual(client, work, tag, op="add"):
    res = client.post(
        "/api/work-tags", json=dict(work=work, revision=labels(client, work)["revision"], tag=tag, op=op)
    )
    assert res.status_code == 200, res.json
    return res.json


def draft(client, *, source="", fmt="", tags=("航海",), ident="", delete=False):
    revision = client.get(API).json["revision"]
    payload = dict(
        revision=revision,
        rule=dict(id=ident, source=source, import_type=fmt, tags=list(tags)),
        delete=delete,
    )
    response = client.post(API + "/preview", json=payload)
    assert response.status_code == 200, response.json
    return dict(payload, token=response.json["token"]), response.json["items"]


def apply(client, proposal, works=()):
    return client.post(API + "/apply", json=dict(proposal, backfill=list(works)))


def test_old_backfill_fresh_import_and_ownership(shelf):
    c, root = shelf
    a, b = upload(c), upload(c, content="同名异版。")
    manual(c, a, "自留")
    manual(c, a, "航海")
    plan, rows = draft(c, source="local", fmt="txt", tags=("航海", "地图"))
    assert {r["work"]["key"] for r in rows} == {a["key"], b["key"]}
    assert labels(c, b)["tags"] == []
    result = apply(c, plan, [a])
    assert result.status_code == 200
    rule_a = result.json["rules"][0]["id"]
    assert labels(c, a)["automatic"] == ["地图", "航海"]
    assert upload(c, content="同名异版。") == b
    assert labels(c, b)["tags"] == []
    new = upload(c, content="新到版本")
    assert labels(c, new)["automatic"] == ["地图", "航海"]
    assert labels(c, new)["manual"] == []
    plan2, _ = draft(c, fmt="txt")
    result2 = apply(c, plan2, [new])
    assert result2.status_code == 200
    manual(c, new, "地图", "remove")
    upload(c, content="新到版本")
    assert labels(c, new)["tags"] == ["航海"]
    deletion, _ = draft(c, ident=rule_a, source="local", fmt="txt", tags=("航海", "地图"), delete=True)
    assert apply(c, deletion).status_code == 200
    assert labels(c, new)["automatic"] == ["航海"]
    assert labels(c, a)["tags"] == ["自留", "航海"]
    assert "地图" in labels(c, new)["suppressed"]
    assert manual(c, new, "地图")["manual"] == ["地图"]
    with sqlite3.connect(root / "import-tags.sqlite3") as db:
        assert db.execute("select count(*) from links where rule=?", (rule_a,)).fetchone() == (0,)
    smart = c.post(
        "/api/shelves", json=dict(op="create", name="航海架", rule=dict(q="tag:航海", kind="", status=""))
    )
    assert smart.status_code == 200, smart.json
    listed = c.get("/api/shelves/" + smart.json["id"]).json
    assert {r["key"] for r in listed["entries"]} == {a["key"], new["key"]}


def test_catalog_and_revision_conflicts_are_atomic(shelf):
    c, _ = shelf
    one = upload(c)
    plan, _ = draft(c, fmt="txt")
    two = upload(c, content="新作品")
    assert apply(c, plan, [one]).status_code == 409
    assert labels(c, one)["tags"] == []
    plan, _ = draft(c, fmt="txt")
    assert apply(c, plan, [one, ref("novel", "invalid")]).status_code == 400
    assert c.get(API).json["revision"] == 0 and labels(c, one)["tags"] == []
    from app import app

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: apply(app.test_client(), plan, [two]).status_code, range(2)))
    assert sorted(results) == [200, 409]
    old = labels(c, two)
    manual(c, two, "另一窗口")
    assert (
        c.post(
            "/api/work-tags", json=dict(work=two, revision=old["revision"], op="remove", tag="航海")
        ).status_code
        == 409
    )
    assert labels(c, two)["tags"] == ["另一窗口", "航海"]
    assert c.post(API + "/preview", json=dict(revision=1, rule=dict(tags=["无筛选"]))).status_code == 400


def test_capture_and_manga_channels(shelf):
    c, root = shelf
    for fmt, source, label in [
        ("web", "web:example.org", "网页"),
        ("cbz", "local_cbz", "图册"),
        ("download", "komga:acctA", "家庭库"),
    ]:
        plan, _ = draft(c, fmt=fmt, source=source, tags=[label])
        assert apply(c, plan).status_code == 200
    raw = dict(url="https://example.org/test", scope="selection", title="海图", text="真实选段。")
    preview = c.post("/api/web-captures/preview", json=raw)
    saved = c.post("/api/web-captures", json=dict(raw, revision=preview.json["revision"]))
    assert saved.status_code == 201, saved.json
    captured = ref("novel", saved.json["key"])
    assert labels(c, captured)["tags"] == ["网页"]
    raw_cbz = comic({"Series": "测量"}, "海图", (83, 112, 144))
    manga = c.post("/api/manga/import?filename=海图.cbz", data=raw_cbz)
    assert manga.status_code == 201, manga.json
    cbz = ref("manga", manga.json["key"], "local_cbz")
    assert labels(c, cbz)["tags"] == ["图册"]
    assert c.post("/api/manga/import?filename=改名.cbz", data=raw_cbz).status_code == 200
    assert labels(c, cbz)["revision"] == 1
    from server import manga_api
    from types import SimpleNamespace

    for account in ("acctA", "acctB"):
        manga_api._manga_dl._write_library(
            SimpleNamespace(name="家庭书库"), "komga:" + account + "~series", "海图", "", 1, 3
        )
    assert labels(c, ref("manga", "acctA~series", "komga"))["tags"] == ["家庭库"]
    assert labels(c, ref("manga", "acctB~series", "komga"))["tags"] == []
    assert labels(c, upload(c))["tags"] == []
    assert (Path(root) / "import-tags.sqlite3").is_file()


def test_rule_edit_removes_only_stale_owned_links(shelf):
    c, _ = shelf
    work = upload(c)
    first, _ = draft(c, fmt="txt", tags=["旧", "永久"])
    ident = apply(c, first, [work]).json["rules"][0]["id"]
    manual(c, work, "永久")
    update, items = draft(c, ident=ident, fmt="epub", tags=["新"])
    assert items[0]["remove"] == ["旧", "永久"] and not items[0]["add"]
    assert labels(c, work)["automatic"] == ["旧", "永久"]
    assert apply(c, update).status_code == 200
    assert labels(c, work)["tags"] == ["永久"]


def test_legacy_editions_and_disk_only_manga(shelf):
    from engine import import_tags
    import json

    c, root = shelf
    work = upload(c)
    (root / "books" / work["key"] / import_tags.RECEIPT).unlink()
    raw = comic({"Series": "航海图册"}, "图版", (42, 100, 142))
    manga = c.post("/api/manga/import?filename=航海.cbz", data=raw)
    key = manga.json["key"]
    # Removing the listing can leave a complete, locally readable edition.
    (root / "manga" / "_library.json").write_text(json.dumps([]))
    cbz = ref("manga", key, "local_cbz")
    spec, rows = draft(c, fmt="txt", source="local")
    assert [r["work"] for r in rows] == [work]
    assert apply(c, spec).status_code == 200
    upload(c)
    assert labels(c, work)["tags"] == []
    spec, rows = draft(c, fmt="cbz", source="local_cbz")
    assert [r["work"] for r in rows] == [cbz]
    assert apply(c, spec, [cbz]).status_code == 200
    assert labels(c, cbz)["automatic"] == ["航海"]


def test_opds_source_and_reimport_through_another_channel(shelf, monkeypatch):
    from contextlib import contextmanager
    from io import BytesIO
    from engine import opds
    from test_epub_import import illustrated_epub

    c, _ = shelf
    plan, _ = draft(c, fmt="epub", source="opds:books.example", tags=["馆藏"])
    assert apply(c, plan).status_code == 200
    content = illustrated_epub()

    @contextmanager
    def resource(url, limit, seconds):
        yield url, "application/epub+zip", BytesIO(content)

    monkeypatch.setattr(opds, "resource", resource)

    def acquire(url):
        return c.post("/api/opds/import", json=dict(url=url, title="归档资料", format="epub"))

    assert acquire("file:///invalid").status_code == 400
    added = acquire("https://books.example/acquisitions/a.epub")
    assert added.status_code == 201, added.json
    work = ref("novel", added.json["key"])
    assert labels(c, work)["automatic"] == ["馆藏"]
    current = labels(c, work)["revision"]
    assert c.post("/api/books/import?filename=新名.epub", data=content).status_code == 200
    assert labels(c, work)["revision"] == current
    assert c.get(API + "/sources").json["sources"] == ["opds:books.example"]


def test_transfer_keeps_each_library_ownership(transfer_libraries):
    c, use = transfer_libraries
    use("original")
    work = upload(c)
    manual(c, work, "原库自留")
    package = test_book_transfer.export(c, **work)
    use("receiver")
    plan, _ = draft(c, fmt="txt", source="transfer", tags=["资料包"])
    assert apply(c, plan).status_code == 200
    preview = test_book_transfer.stage(c, package)
    assert labels(c, work)["tags"] == []
    assert test_book_transfer.confirm(c, preview).status_code == 200
    assert labels(c, work)["tags"] == ["资料包"]
    again = test_book_transfer.stage(c, package)
    assert again["status"] == "identical"
    assert test_book_transfer.confirm(c, again).status_code == 200
    assert labels(c, work)["revision"] == 1
    use("original")
    assert labels(c, work)["tags"] == ["原库自留"]


def test_source_download_and_tag_write_retry(shelf, monkeypatch):
    from engine import import_tags
    from engine.crawler import Book, CrawlTask

    c, root = shelf
    plan, _ = draft(c, fmt="download", source="source-a")
    assert apply(c, plan).status_code == 200
    for source in ("source-a", "source-b"):
        info = {"uid": source}
        job = CrawlTask(info, "urn:field", str(root / "books" / source))
        job.book = Book(info, job.book_url)
        job.book.chapters = [{"name": "第一章", "url": "urn:field:1"}]
        job._save_state()
        job._save_state()
    assert labels(c, ref("novel", "source-a"))["tags"] == ["航海"]
    assert labels(c, ref("novel", "source-b"))["tags"] == []
    plan, _ = draft(c, fmt="txt")
    assert apply(c, plan).status_code == 200
    with monkeypatch.context() as failure:

        def unavailable(*args, **kwargs):
            raise sqlite3.OperationalError("unavailable")

        failure.setattr(import_tags, "database", unavailable)
        assert c.post("/api/books/import?filename=测绘.txt", data=b"field data").status_code == 503
    retry = c.post("/api/books/import?filename=测绘.txt", data=b"field data")
    assert retry.status_code == 200, retry.json
    assert labels(c, ref("novel", retry.json["key"]))["tags"] == ["航海"]


def test_invalid_bodies_and_storage_failure(shelf):
    c, root = shelf
    for payload in [b"null", b"{}", b"[]", b"{"]:
        assert c.post(API + "/preview", data=payload, content_type="application/json").status_code == 400
    res = c.post(API + "/apply", data=b" " * (4 * 1024 * 1024 + 1), content_type="application/json")
    assert res.status_code == 413 and res.json["ok"] is False
    (root / "import-tags.sqlite3").write_bytes(b"corrupt")
    assert c.get(API).status_code == 503


def test_absent_edition_keeps_manual_decision_on_rule_edit(shelf):
    c, root = shelf
    work = upload(c)
    rule, _ = draft(c, fmt="txt", tags=["旧标签", "馆藏"])
    rid = apply(c, rule, [work]).json["rules"][0]["id"]
    manual(c, work, "旧标签")
    # Simulate an unavailable edition without touching any media outside the fixture.
    (root / "books" / work["key"]).rename(root / "offline")
    edit, items = draft(c, fmt="txt", ident=rid, tags=["馆藏", "新版"])
    assert items[0]["remove"] == ["旧标签"] and items[0]["add"] == []
    assert apply(c, edit).status_code == 200
    assert labels(c, work)["automatic"] == ["馆藏"]
    assert labels(c, work)["manual"] == ["旧标签"]
