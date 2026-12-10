"""Update a previously delivered EPUB through the public preview and download paths."""

# ruff: noqa: F811 -- the shared pytest fixture is injected by name.
import hashlib
import io
import json
import os
import shutil
import subprocess
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from test_epub_preview_check import BASE, OPTIONS, library  # noqa: F401

from engine.app_utils import cache_key_of
from engine.epub_editions import MANIFEST


def original(client):
    revision = client.get(BASE + "/epub/preview", query_string=OPTIONS).json["revision"]
    response = client.get(BASE + "/epub", query_string=dict(OPTIONS, revision=revision))
    assert response.status_code == 200
    return response.data


def update(client, raw, revision=None, options=OPTIONS):
    path = "/epub/update/preview" if revision is None else "/epub/update"
    query = options if revision is None else dict(options, revision=revision)
    return client.post(
        BASE + path, data=raw, query_string=query, content_type="application/epub+zip"
    )


def append(directory, state, title, body, key):
    ch = {"name": title, "url": f"local:variant/{key}"}
    state["chapters"].append(ch)
    (directory / (cache_key_of(ch["url"]) + ".cache")).write_text(body)
    (directory / "_state.json").write_text(json.dumps(state))
    return ch


def inspect(raw):
    with ZipFile(io.BytesIO(raw)) as archive:
        manifest = json.loads(archive.read(MANIFEST))
        root = ET.fromstring(archive.read("EPUB/nav.xhtml"))
        links = [node.get("href") for node in root.findall(".//{*}a")]
        pkg = ET.fromstring(archive.read("EPUB/package.opf"))
        spine = [n.get("idref") for n in pkg.findall(".//{*}spine/{*}itemref")]
        assert links == [r + ".xhtml" for r in spine]
        log = archive.read("EPUB/revisions.xhtml") if "revisions" in spine else b""
        return manifest, spine, "".join(ET.fromstring(log).itertext()) if log else ""


def test_changing_order_duplicates_removals_history_and_urls(library):
    app, folder, state = library
    client = app.test_client()
    saved = original(client)
    manifest, paths, _ = inspect(saved)
    assert paths == ["chapter-1", "chapter-2"]
    assert len({r["key"] for r in manifest["chapters"]}) == 2
    assert b"https://book.invalid" not in json.dumps(manifest).encode()
    same = update(client, saved).json
    assert same["file_sha256"] == hashlib.sha256(saved).hexdigest()
    assert (
        not same["changed"]
        and update(client, saved, same["revision"]).status_code == 409
    )
    a, b = state["chapters"][-2:]
    (folder / (cache_key_of(b["url"]) + ".cache")).write_text("改写后的蓝色雨伞。")
    new = append(folder, state, "开场 <序>", "新作的序言。", "foreword")
    state["chapters"] = [new, b, a]
    (folder / "_state.json").write_text(json.dumps(state))
    first = update(client, saved).json
    assert first["added"] == [{"name": new["name"], "index": 1}]
    assert first["revised"] == [{"name": b["name"], "index": 2}]
    assert (
        first["reordered"] and first["removed"] == [] and not first["metadata_changed"]
    )
    response = update(client, saved, first["revision"])
    assert (
        response.status_code == 200
        and response.headers["X-Export-Revision"] == first["revision"]
    )
    one = response.data
    record, paths, journal = inspect(one)
    assert paths == ["chapter-3", "chapter-2", "chapter-1", "revisions"]
    assert (
        len(record["history"]) == 1
        and new["name"] in journal
        and "调整了章节顺序" in journal
    )
    assert not update(client, one).json["changed"]
    state["chapters"].pop(1)
    state["book"]["author"] = "新版作者"
    (folder / "_state.json").write_text(json.dumps(state))
    second = update(client, one).json
    assert second["removed"] == [{"name": b["name"], "index": 2}]
    assert (
        not second["reordered"]
        and second["metadata_changed"]
        and second["history_count"] == 1
    )
    two = update(client, one, second["revision"]).data
    record, paths, journal = inspect(two)
    assert paths == ["chapter-3", "chapter-1", "revisions"]
    assert len(record["history"]) == 2 and "移除" in journal and "新增" in journal


def test_reject_stale_input_external_edits_and_unrelated_editions(library, tmp_path):
    app, folder, state = library
    client = app.test_client()
    raw = original(client)
    append(folder, state, "另一章", "新的一章。", "a")
    preview = update(client, raw).json
    append(folder, state, "再一章", "更多正文。", "b")
    assert update(client, raw, preview["revision"]).status_code == 409
    preview = update(client, raw).json
    assert (
        update(
            client, raw, preview["revision"], {**OPTIONS, "vertical": "0"}
        ).status_code
        == 409
    )
    edited = io.BytesIO(raw)
    with ZipFile(edited, "a") as zipfile:
        zipfile.writestr("META-INF/my-bookmarks", "external mark")
    assert update(client, edited.getvalue()).status_code == 409
    assert update(client, b"not a zip").status_code == 400
    foreign = io.BytesIO()
    with ZipFile(foreign, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
    assert update(client, foreign.getvalue()).status_code == 400
    shutil.copytree(folder, tmp_path / "second-copy")
    response = client.post("/api/books/second-copy/epub/update/preview", data=raw)
    assert response.status_code == 409
    assert (folder / "_state.json").read_text() == json.dumps(state)


def test_official_epubcheck_for_updated_copy(library, tmp_path):
    app, folder, state = library
    jar = os.environ.get("EPUBCHECK_JAR")
    if not jar and not shutil.which("epubcheck"):
        pytest.skip("install EPUBCheck or set EPUBCHECK_JAR")
    client = app.test_client()
    raw = original(client)
    append(folder, state, "复核", "新的普通段落。", "validate")
    updated = update(client, raw, update(client, raw).json["revision"]).data
    tool = [os.environ.get("JAVA", "java"), "-jar", jar] if jar else ["epubcheck"]
    for label, data in [("original", raw), ("updated", updated)]:
        path = tmp_path / (label + ".epub")
        path.write_bytes(data)
        run = subprocess.run(
            [*tool, "--failonwarnings", str(path)],
            text=True,
            capture_output=True,
            check=False,
        )
        assert run.returncode == 0, run.stdout + run.stderr


def test_legacy_export_accepts_verified_prefix_and_preserves_external_edits(library):
    app, folder, state = library
    client = app.test_client()
    raw = original(client)

    def legacy_copy(edit=False):
        buf = io.BytesIO()
        with ZipFile(io.BytesIO(raw)) as source, ZipFile(buf, "w") as result:
            for item in source.infolist():
                if item.filename != MANIFEST:
                    content = source.read(item)
                    if edit and item.filename == "EPUB/chapter-1.xhtml":
                        content = content.replace(
                            b"</p>", "<br/>个人笔记</p>".encode(), 1
                        )
                    result.writestr(item, content)
        return buf.getvalue()

    old = legacy_copy()
    append(folder, state, "新增的第 3 章", "不改动前两章。", "new")
    after = update(client, old).json
    assert (
        after["added"] == [{"name": "新增的第 3 章", "index": 3}]
        and not after["revised"]
    )
    saved = update(client, old, after["revision"]).data
    assert inspect(saved)[1] == ["chapter-1", "chapter-2", "chapter-3", "revisions"]
    assert update(client, legacy_copy(edit=True)).status_code == 409
    ch = state["chapters"][2]
    (folder / (cache_key_of(ch["url"]) + ".cache")).write_text("修改旧章。")
    assert update(client, old).status_code == 409


def test_replaced_source_in_same_library_slot_cannot_update_old_file(library):
    app, folder, state = library
    client = app.test_client()
    original_file = original(client)
    state["book"]["book_url"] = "urn:different-edition"
    (folder / "_state.json").write_text(json.dumps(state))
    assert update(client, original_file).status_code == 409


def test_historical_link_never_moves_to_a_reused_title_or_ordinal(library):
    app, folder, state = library
    client = app.test_client()
    a = original(client)
    removed = state["chapters"][-1]
    (folder / (cache_key_of(removed["url"]) + ".cache")).write_text("潮汐表已修订。")
    change = update(client, a).json
    b = update(client, a, change["revision"]).data
    state["chapters"].remove(removed)
    append(folder, state, removed["name"], "同名的新章节。", "different-url")
    change = update(client, b).json
    c = update(client, b, change["revision"]).data
    with ZipFile(io.BytesIO(c)) as archive:
        journal = ET.fromstring(archive.read("EPUB/revisions.xhtml"))
        assert "EPUB/chapter-2.xhtml" not in archive.namelist()
        assert [(link.get("href"), link.text) for link in journal.findall(".//{*}a")] == [
            ("chapter-3.xhtml", "当时目录第 2 章 · 雨夜")]
        text = "".join(journal.itertext())
        assert "原目录第 2 章 · 雨夜" in text
        assert [h.get("id") for h in journal.findall(".//{*}h2")] == ["revision-2", "revision-1"]


def test_old_revision_without_identity_keeps_its_original_label(library):
    from engine.epub_editions import digest
    app, folder, state = library
    client = app.test_client()
    a = original(client)
    append(folder, state, "雨夜", "海面的月光。", "bay")
    b = update(client, a, update(client, a).json["revision"]).data
    legacy = io.BytesIO()
    with ZipFile(io.BytesIO(b)) as src, ZipFile(legacy, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == MANIFEST:
                manifest = json.loads(data)
                change, = manifest["history"]
                del change["parent_sha256"]
                del change["added"][0]["cid"]
                del manifest["checksum"]
                manifest["checksum"] = digest(manifest)
                data = json.dumps(manifest).encode()
            dst.writestr(src.getinfo(name), data)
    old = legacy.getvalue()
    append(folder, state, "港口", "钟声响起。", "shore")
    c = update(client, old, update(client, old).json["revision"]).data
    with ZipFile(io.BytesIO(c)) as archive:
        journal = ET.fromstring(archive.read("EPUB/revisions.xhtml"))
        assert "当时目录第 3 章 · 雨夜" in "".join(journal.itertext())
        assert [link.text for link in journal.findall(".//{*}a")] == ["当时目录第 4 章 · 港口"]


def test_resume_an_imported_revision_with_reordered_identical_titles(library, monkeypatch):
    from server import novel_api
    from test_reading_position import post, save_novel

    app, folder, state = library
    client = app.test_client()
    monkeypatch.setattr(novel_api, "BOOK_PROGRESS_FILE", str(folder.parent / "progress.json"))

    def imported(raw):
        reply = client.post("/api/books/import", query_string={"filename": "雨夜.epub"}, data=raw)
        assert reply.status_code == 201, reply.json
        key = reply.json["key"]
        return {"kind": "novel", "key": key}, json.loads((folder.parent / key / "_state.json").read_text())["chapters"]

    first = original(client)
    old, chapters = imported(first)
    save_novel(client, old, chapters[1], 2, 37)
    left, right = state["chapters"][-2:]
    state["chapters"] = [right, left]
    (folder / "_state.json").write_text(json.dumps(state))
    second = update(client, first, update(client, first).json["revision"]).data
    new, revised = imported(second)
    preview = post(client, "preview", new, previous=old).json
    assert chapters[1]["name"] == revised[1]["name"]  # Label-only matching recommends the wrong passage.
    assert preview["suggestion"]["id"] == revised[0]["url"]
    assert preview["current"] is None
    reply = post(client, "apply", new, previous=old, revision=preview["revision"],
                 chapter_id=revised[0]["url"], position="previous")
    assert reply.status_code == 200 and reply.json["index"] == 1
    assert client.get(f"/api/books/{old['key']}/progress").json["idx"] == 2
    assert client.get(f"/api/books/{new['key']}/progress").json["pct"] == 37

    independent, _ = imported(original(client))
    assert post(client, "preview", independent, previous=old).json["suggestion"] is None
    old_original = folder.parent / old["key"] / "original.epub"
    intact = old_original.read_bytes()
    try:
        old_original.write_bytes(b"changed original")
        assert post(client, "preview", new, previous=old).json["suggestion"] is None
    finally:
        old_original.write_bytes(intact)

    state["chapters"] = [left]
    append(folder, state, right["name"], "同名新正文", "another")
    third = update(client, second, update(client, second).json["revision"]).data
    replacement, _ = imported(third)
    assert post(client, "preview", replacement, previous=old).json["suggestion"] is None


def test_browser_claims_reordered_epub_then_reads_the_surviving_passage(library, reader_browser, monkeypatch):
    from playwright.sync_api import expect
    from server import novel_api
    from test_reading_position import save_novel
    from test_reading_position_web import open_recovery, button, api_response

    app, folder, state = library
    client = app.test_client()
    monkeypatch.setattr(novel_api, "BOOK_PROGRESS_FILE", str(folder.parent / "progress.json"))
    base, page = reader_browser

    def upload(raw):
        page.goto(base + "/library?tab=downloaded")
        with page.expect_response(lambda r: "/import?filename=" in r.url) as imported:
            page.get_by_label("导入 TXT、EPUB 或 CBZ").set_input_files(
                {"name": "雨夜.epub", "mimeType": "application/epub+zip", "buffer": raw})
        assert imported.value.status == 201
        key = imported.value.json()["key"]
        page.get_by_role("link", name="打开作品", exact=True).click()
        return {"kind": "novel", "key": key}, json.loads((folder.parent / key / "_state.json").read_text())["chapters"]

    first = original(client)
    old, chapters = upload(first)
    save_novel(client, old, chapters[1], 2, 0)
    initial = client.get(f"/api/books/{old['key']}/progress").json
    state["chapters"] = list(reversed(state["chapters"][-2:]))
    (folder / "_state.json").write_text(json.dumps(state))
    updated = update(client, first, update(client, first).json["revision"]).data
    target, revised = upload(updated)
    dialog = open_recovery(page, "novel")
    with api_response(page, "preview") as proof:
        button(dialog.locator("article").filter(has_text=old["key"]), "选择此旧版本").click()
    assert proof.value.json()["suggestion"]["id"] == revised[0]["url"]
    row = dialog.locator("article").filter(has_text=revised[0]["name"])
    expect(row).to_contain_text("建议")
    button(row, "选择此章").click()
    dialog.get_by_label("所选章开头").check()
    with api_response(page, "apply") as applied:
        button(dialog, "确认使用此位置").click()
    assert applied.value.json()["index"] == 1
    button(dialog, "关闭").click()
    page.locator("#read-btn").click()
    expect(page.locator("#toolbar-chapter")).to_contain_text(revised[0]["name"])
    expect(page.locator("body")).to_contain_text("她收起蓝色的雨伞。")
    assert client.get(f"/api/books/{old['key']}/progress").json == initial
