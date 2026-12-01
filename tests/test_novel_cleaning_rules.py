"""Source rules act only through a confirmed cache review in an isolated library."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from engine import cleaning_rules, text_recovery
from engine.app_utils import cache_key_of
from server import novel_api, state


def rule(kind, find, replace=""):
    return {"kind": kind, "find": find, "replace": replace}


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app

    books = tmp_path / "books"
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    monkeypatch.setattr(state, "BOOKS_DIR", str(books))

    def create(key, uid="source-A", bodies=("海图旧称。",), **extra):
        directory = books / key
        directory.mkdir(parents=True)
        chapters = []
        files = []
        for i, body in enumerate(bodies):
            chapter = {"name": "旧称的航路", "url": f"https://fixture.invalid/{key}/{i}",
                           "images": {"〔插图 1〕": {"alt": "合成示意图"}}}
            path = directory / (cache_key_of(chapter["url"]) + ".cache")
            path.write_bytes(body.encode())
            chapters.append(chapter)
            files.append(path)
        book = {"source_uid": uid, "name": "同名作品", "source_name": "同名书源"}
        (directory / "_state.json").write_text(json.dumps(dict(book=book, chapters=chapters,
            completed=[ch["url"] for ch in chapters], **extra)), encoding="utf-8")
        return f"/api/books/{key}/reclean", files

    return app.test_client(), create


def save(client, path, rules, revision=None):
    if revision is None:
        revision = client.get(path + "/rules").json["revision"]
    return client.post(path + "/rules", json={"version": 1, "rules": rules, "revision": revision})


def confirm(client, path, preview, keep=()):
    return client.post(path, json={"dry_run": False, "revision": preview["revision"], "keep": list(keep)})


def test_scope_portable_json_and_isolation(library):
    c, create = library
    a, _ = create("a")
    b, _ = create("b")
    other, _ = create("other", "source-B")
    local, _ = create("local", "source-A", local_import={"format": "epub"})
    local2, _ = create("local2", "local")
    unknown, _ = create("unknown", None)
    unknown2, _ = create("unknown2", "")
    initial = c.get(a + "/rules").json
    assert set(initial) == {"ok", "scope", "scope_label", "revision", "version", "rules"}
    assert initial["scope"] == "source" and initial["rules"] == [] and initial["scope_label"]
    assert c.get(b + "/rules").json == initial
    assert c.get(other + "/rules").json["revision"] != initial["revision"]
    for path in (local, local2, unknown, unknown2):
        assert c.get(path + "/rules").json["scope"] == "book"

    rows = [rule("literal", "海图", "航线🌊"), rule("line", "岸边告示"), rule("line_prefix", "招募：", "公告")]
    portable = json.dumps({"version": 1, "rules": rows}, ensure_ascii=False).encode("utf-8")
    result = c.post(a + "/rules", json={**json.loads(portable), "revision": initial["revision"]})
    assert result.status_code == 200 and result.cache_control.no_store
    shared = c.get(b + "/rules").json
    assert shared == result.json and shared["rules"] == rows
    assert json.dumps({k: shared[k] for k in ("version", "rules")}, sort_keys=True) == json.dumps(
        json.loads(portable.decode("utf-8")), sort_keys=True)
    assert save(c, local, rows).json["scope"] == "book"
    assert all(c.get(path + "/rules").json["rules"] == [] for path in (other, local2, unknown, unknown2))
    assert c.get("/api/books/missing/reclean/rules").status_code == 404


def test_review_diff_keep_actual_export_and_original_restore(library):
    c, create = library
    original = ("旧称的航路\r\n\r\n旧称沿海航行。\r\n岸边告示\r\n招募：甲乙\r\n〔插图 1〕\r\n"
                "她说：“我想给朋友推书。”\r\n招募在句中保留。")
    promo = "旧称的航路\n招募：单独一章"
    path, files = create("edition", bodies=(original, promo, "旧称必须保留。"))
    docs = [rule("literal", "旧称", "新称"), rule("line", "岸边告示"), rule("line_prefix", "招募："),
            rule("literal", "插图", "图像"), rule("line", "未出现")]
    assert save(c, path, docs).json["ok"]
    assert [f.read_bytes() for f in files] == [v.encode() for v in (original, promo, "旧称必须保留。")]
    preview = c.post(path).json
    assert [r["hits"] for r in preview["rule_feedback"]] == [2, 1, 2, 0, 0]
    assert preview["changed"] == 2 and preview["auto_retained_count"] == 1
    first, whole, keep = preview["candidates"]
    assert not whole["changed"] and "全部正文" in whole["review_reason"]
    diff = c.get(path + "/diff/" + first["id"], query_string={"version": first["version"]}).json
    assert "自定义规则 1" in " ".join(diff["rules"])
    assert not (files[0].parent / ".reclean-originals").exists()
    assert c.post(path, json={"dry_run": False}).status_code == 409
    out = confirm(c, path, preview, [keep["id"]]).json
    assert out["txt_rebuilt"] and out["changed"] == 1 and not out["failed"]
    body = files[0].read_bytes().decode()
    assert body.startswith("旧称的航路\r\n") and "新称沿海航行。" in body and "〔插图 1〕" in body
    assert "岸边告示" not in body and "招募：甲乙" not in body and "招募在句中保留。" in body
    assert files[1].read_text() == promo and files[2].read_text() == "旧称必须保留。"
    txt_path = path.removesuffix("/reclean") + "/txt"
    txt = c.get(txt_path).data.decode("utf-8-sig")
    assert all(t in txt for t in ("旧称的航路", "新称沿海航行。", "给朋友推书", "招募：单独一章", "旧称必须保留。"))
    assert "招募：甲乙" not in txt and "岸边告示" not in txt
    item, = c.get(path + "/recovery").json["items"]
    result = c.post(path + "/restore", json={"dry_run": False, "ids": [item["id"]]}).json
    assert result["restored"] == 1 and result["txt_rebuilt"] and files[0].read_bytes() == original.encode()
    txt = c.get(txt_path).data.decode("utf-8-sig")
    assert "岸边告示" in txt and "招募：甲乙" in txt and "旧称沿海航行" in txt


def test_self_containing_ordered_rules_repreview_and_source_aba(library):
    c, create = library
    path, (file,) = create("cycle", bodies=("海图初稿。",))
    peer, _ = create("peer")
    rows = [rule("literal", "海图", "海图甲"), rule("literal", "甲", "乙")]
    assert save(c, peer, rows).json["ok"]
    review = c.post(path).json
    assert confirm(c, path, review).json["changed"] == 1 and file.read_text() == "海图乙初稿。"
    assert confirm(c, path, review).status_code == 409
    assert c.post(path).json["changed"] == 0
    assert confirm(c, path, c.post(path).json).json["changed"] == 0
    assert save(c, peer, list(reversed(rows))).json["ok"]
    reordered = c.post(path).json
    assert reordered["changed"] == 1
    assert confirm(c, path, reordered).json["changed"] == 1 and file.read_text() == "海图甲初稿。"
    assert c.post(path).json["changed"] == 0
    assert save(c, peer, []).json["ok"]
    cleared = c.post(path).json
    assert cleared["changed"] == 1 and c.post(path, json={"dry_run": False}).status_code == 409
    row, = cleared["candidates"]
    assert save(c, peer, [rule("literal", "不存在", "不相干")]).json["ok"]
    assert save(c, peer, []).json["ok"]
    assert confirm(c, path, cleared).status_code == 409
    assert c.get(path + "/diff/" + row["id"], query_string={"version": row["version"]}).status_code == 409
    assert file.read_text() == "海图甲初稿。"
    assert confirm(c, path, c.post(path).json).json["changed"] == 1
    assert file.read_text() == "海图初稿。"
    file.write_text("重新下载的海图版本。")
    assert save(c, peer, rows).json["ok"]
    assert confirm(c, path, c.post(path).json).json["changed"] == 1
    assert file.read_text() == "重新下载的海图乙版本。"


@pytest.mark.parametrize("bad", [
    {"version": True, "rules": []}, {"version": 2, "rules": []}, {"version": 1, "rules": {}},
    {"rules": [rule("literal", "")]}, {"rules": [rule("literal", "甲", "甲")]},
    {"rules": [rule("line", "甲\n乙")]}, {"rules": [rule("regex", "甲")]},
    {"rules": [rule("literal", "甲"), rule("literal", "甲", "乙")]},
    {"rules": [rule("line", "甲", None)]}, {"rules": [rule("literal", "甲", "\ud800")]},
])
def test_invalid_rule_save_preserves_current_edition(library, bad):
    c, create = library
    path, _ = create("reject")
    current = save(c, path, [rule("line", "正文以外")]).json
    response = c.post(path + "/rules", json={"revision": current["revision"], "version": 1, **bad})
    assert response.status_code == 400 and response.json["error"]
    assert c.get(path + "/rules").json == current


def test_concurrent_scope_writes_and_failed_store(library, monkeypatch):
    c, create = library
    a, (file,) = create("a")
    b, _ = create("b")
    initial = c.get(a + "/rules").json
    start = Barrier(2)

    def submit(path):
        with c.application.test_client() as client:
            start.wait(3)
            return save(client, path, [rule("line", path)], initial["revision"]).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, (a, b))) == [200, 409]
    current = c.get(a + "/rules").json

    def full(*args):
        raise OSError("synthetic storage error")

    monkeypatch.setattr(cleaning_rules, "atomic_write", full)
    assert save(c, b, []).status_code == 503
    assert c.get(a + "/rules").json == current
    store = cleaning_rules.RuleScope.for_book(file.parent).path
    store.write_bytes(b'{"broken"')
    assert c.get(b + "/rules").status_code == 409
    assert save(c, a, [], current["revision"]).status_code == 409
    assert c.post(a, json={"dry_run": False}).status_code == 409
    assert store.read_bytes() == b'{"broken"'


def test_source_write_during_confirm_and_retry_after_interrupted_chapter(library, monkeypatch):
    from engine import cleaning_review

    c, create = library
    a, files = create("apply", bodies=("海图首段。", "海图尾段。"))
    b, _ = create("peer")
    old = save(c, b, [rule("literal", "海图", "海图新版")]).json
    preview = c.post(a).json
    entered, resume, attempted = Event(), Event(), Event()
    write = cleaning_review.save_cleaned_cache

    def interrupt(directory, filename, *args, **kwargs):
        if filename == files[0].name:
            entered.set()
            assert resume.wait(3)
        if filename == files[1].name:
            raise OSError("simulated write failure")
        return write(directory, filename, *args, **kwargs)

    def apply():
        with c.application.test_client() as client:
            return confirm(client, a, preview).json

    def edit():
        with c.application.test_client() as client:
            attempted.set()
            return save(client, b, [rule("literal", "海图", "海图修订")], old["revision"])

    with monkeypatch.context() as patch, ThreadPoolExecutor(2) as pool:
        patch.setattr(cleaning_review, "save_cleaned_cache", interrupt)
        applying = pool.submit(apply)
        assert entered.wait(3)
        editing = pool.submit(edit)
        assert attempted.wait(3) and not editing.done()
        resume.set()
        result = applying.result(timeout=5)
        assert result["changed"] == 1 and result["failed"][0]["index"] == 2
        assert editing.result(timeout=5).status_code == 200
    assert [p.read_text() for p in files] == ["海图新版首段。", "海图尾段。"]
    assert confirm(c, a, preview).status_code == 409
    assert confirm(c, a, c.post(a).json).json["changed"] == 2
    assert [p.read_text() for p in files] == ["海图修订首段。", "海图修订尾段。"]


def test_prepared_original_survives_cache_write_failure(library, monkeypatch):
    c, create = library
    path, (file,) = create("interrupted")
    assert save(c, path, [rule("literal", "海图", "海图新版")]).json["ok"]
    preview = c.post(path).json
    def fail(*args, **kwargs):
        raise OSError("synthetic cache write failure")
    with monkeypatch.context() as patch:
        patch.setattr(text_recovery, "atomic_write_text", fail)
        result = confirm(c, path, preview).json
    assert result["changed"] == 0 and result["failed"] and file.read_text() == "海图旧称。"
    assert confirm(c, path, preview).json["changed"] == 1
    assert file.read_text() == "海图新版旧称。" and c.post(path).json["changed"] == 0


def test_image_collision_blocks_every_reviewed_write(library):
    c, create = library
    path, files = create("markers", bodies=("海图在此。", "普通插句\n〔插图 1〕"))
    assert save(c, path, [rule("literal", "海图", "新海图"), rule("line", "普通插句", "〔插图 1〕")]).json["ok"]
    preview = c.post(path).json
    assert preview["failed"][0]["index"] == 2 and "插图" in preview["failed"][0]["reason"]
    assert confirm(c, path, preview).status_code == 409
    assert files[0].read_text() == "海图在此。" and not (files[0].parent / ".reclean-originals").exists()


def test_return_to_an_earlier_cleaned_edition_and_full_chapter_guard(library):
    c, create = library
    path, (file,) = create("history", bodies=("岸标：旧读数\n正文一行。",))
    source = file.parent / "original.txt"
    source.write_bytes("合成导入原件。\r\n".encode())
    original_bytes = source.read_bytes()
    rows = [rule("line_prefix", "岸标：", "岸标：新值"), rule("literal", "新值", "新值甲")]
    assert save(c, path, rows).json["ok"]
    assert confirm(c, path, c.post(path).json).json["changed"] == 1
    first = file.read_bytes()
    assert first.decode() == "岸标：新值甲\n正文一行。"
    assert c.post(path).json["changed"] == 0
    assert save(c, path, [rule("line_prefix", "岸标：", "岸标：修订")]).json["ok"]
    assert confirm(c, path, c.post(path).json).json["changed"] == 1
    item, = [r for r in c.get(path + "/recovery").json["items"] if r["restorable"]]
    assert c.post(path + "/restore", json={"dry_run": False, "ids": [item["id"]]}).json["restored"] == 1
    assert file.read_bytes() == first
    assert save(c, path, rows).json["ok"]
    assert c.post(path).json["changed"] == 0
    assert save(c, path, [rule("line_prefix", "岸标："), rule("line", "正文一行。")]).json["ok"]
    guarded = c.post(path).json
    assert guarded["auto_retained_count"] == 1 and guarded["changed"] == 0
    assert confirm(c, path, guarded).json["changed"] == 0
    assert file.read_bytes() == first and source.read_bytes() == original_bytes


def test_matching_preserves_literal_characters_line_boundaries_and_order():
    rows = [rule("literal", "[海].*\r\n岸", "湾"), rule("line", "告示"), rule("line_prefix", "旗：", "已登记")]
    hits = [0] * len(rows)
    text = "[海].*\r\n岸边。\r\n告示\r\n 告示 \r\n旗：今日值班\r\n对话含旗：明日。"
    assert cleaning_rules.apply_rules(text, rows, hits) == "湾边。\r\n 告示 \r\n已登记\r\n对话含旗：明日。"
    assert hits == [1, 1, 1]


def test_missing_original_blocks_further_reviewed_writes(library):
    c, create = library
    path, files = create("lost-original", bodies=("旧称沿海航行。", "正文完整。"))
    assert save(c, path, [rule("literal", "旧称", "旧称甲")]).json["ok"]
    assert confirm(c, path, c.post(path).json).json["changed"] == 1
    assert save(c, path, [rule("literal", "旧称", "旧称乙"), rule("line", "正文完整。", "另一段。")]).json["ok"]
    preview = c.post(path).json
    archive, = (files[0].parent / ".reclean-originals").glob("*.json")
    archive.unlink()
    assert confirm(c, path, preview).status_code == 409
    new = c.post(path).json
    assert new["failed"][0]["index"] == 1 and confirm(c, path, new).status_code == 409
    assert files[0].read_text() == "旧称甲沿海航行。" and files[1].read_text() == "正文完整。"
