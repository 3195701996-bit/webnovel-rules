from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from novel_detail_web_actions import open_novel_tools

from engine.app_utils import cache_key_of


@pytest.fixture
def libraries(tmp_path, monkeypatch):
    from app import app
    from server import manga_api, novel_api, state
    from engine.manga import download_manager as dm

    def use(label):
        root = tmp_path / label
        root.mkdir(exist_ok=True)
        manga = root / "manga"
        paths = dict(
            DATA_DIR=root,
            BOOKS_DIR=root / "books",
            BOOK_PROGRESS_FILE=root / "book_progress.json",
            MANGA_DIR=manga,
            MANGA_DOWNLOADS_DIR=manga / "downloads",
            MANGA_CACHE_DIR=manga / "_cache",
            MANGA_LIBRARY_FILE=manga / "_library.json",
            MANGA_FAV_FILE=manga / "_favorites.json",
            MANGA_HISTORY_FILE=manga / "_history.json",
        )
        for module in (manga_api, novel_api, state):
            for field, path in paths.items():
                if hasattr(module, field):
                    monkeypatch.setattr(module, field, str(path))
        manager = dm.DownloadManager()
        manager._library_file = str(paths["MANGA_LIBRARY_FILE"])
        monkeypatch.setattr(manga_api, "_manga_dl", manager)
        monkeypatch.setattr(dm, "library_change_hook", None)
        return root

    return app.test_client(), use


def export(client, **query):
    preview = client.get("/api/transfer/preview", query_string=query)
    assert preview.status_code == 200, preview.data
    response = client.get(
        "/api/transfer/export",
        query_string=dict(**query, revision=preview.json["revision"]),
    )
    assert response.status_code == 200, response.data
    raw = response.data
    response.close()
    return raw


def stage(client, raw):
    preview = client.post("/api/transfer/import", data=raw)
    assert preview.status_code == 200, preview.data
    return preview.json


def confirm(client, preview):
    return client.post(
        "/api/transfer/import/" + preview["token"],
        json={"revision": preview["revision"]},
    )


def test_imported_epub_can_move_to_another_library_with_original_navigation(libraries):
    from test_publication_navigation_api import annotated_book
    client, use = libraries
    use("from")
    raw = annotated_book()
    key = client.post("/api/books/import?filename=考察记录.epub", data=raw).json["key"]
    package = export(client, kind="novel", key=key)
    use("to")
    assert confirm(client, stage(client, package)).status_code == 200
    url = "/api/books/" + key
    assert client.get(url + "/original").data == raw
    nav = client.get(url + "/publication-navigation").json
    target, = [p for p in nav["pages"] if p["label"] == "42"]
    chapter = client.get(url + "/chapter/" + str(target["index"])).json
    assert (chapter["url"], chapter["revision"]) == (target["url"], target["revision"])
    assert target["paragraph"] == 1 and "追加调查" in chapter["content"]


@pytest.mark.parametrize("tamper", [False, True])
def test_volume_identity_survives_transfer_to_another_library(libraries, tamper):
    from test_epub_import import illustrated_epub

    client, use = libraries
    root = use("from")
    toc = ('<html xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol>'
           '<li><span>第1卷</span><ol><li><a href="t.xhtml#one">同名</a></li></ol></li>'
           '<li><span>第2卷</span><ol><li><a href="end.xhtml">同名</a></li></ol></li>'
           '</ol></nav></body></html>')
    raw = illustrated_epub(extra={"Book/toc": toc})
    key = client.post("/api/books/import?filename=分卷.epub", data=raw).json["key"]
    endpoint = "/api/books/" + key + "/volume-export"
    original = client.get(endpoint).json["volumes"]
    assert [row["label"] for row in original] == ["第1卷", "第2卷"]
    if tamper:
        path = root / "books" / key / "_state.json"
        record = json.loads(path.read_bytes())
        record["chapters"][0]["volume_id"] = record["chapters"][-1]["volume_id"]
        path.write_text(json.dumps(record), encoding="utf-8")
    transfer = export(client, kind="novel", key=key)
    dest = use("to")
    if tamper:
        assert client.post("/api/transfer/import", data=transfer).status_code == 400
        assert not (dest / "books" / key).exists()
    else:
        assert confirm(client, stage(client, transfer)).status_code == 200
        assert client.get(endpoint).json["volumes"] == original


@pytest.mark.parametrize(("field", "value"), [
    ("epub_cover", "../outside.png"),
    ("epub_volume_catalog", True),
    ("epub_volume_catalog", 1),
    ("tags", [{"label": "unexpected object"}]),
    ("publisher_accessibility", {"summary": "说明", "features": {"other": "value"}}),
    ("publication_navigation", {"pages": [{}], "landmarks": []}),
    ("unknown_field", "value"),
])
def test_malformed_publication_fields_are_rejected_before_transfer(libraries, field, value):
    client, use = libraries
    root = use("from")
    key = client.post("/api/books/import?filename=test.txt", data="记录。".encode()).json["key"]
    path = root / "books" / key / "_state.json"
    state = json.loads(path.read_bytes())
    state["book"][field] = value
    path.write_text(json.dumps(state), encoding="utf-8")
    raw = export(client, kind="novel", key=key)
    dest = use("to")
    assert client.post("/api/transfer/import", data=raw).status_code == 400
    assert not (dest / "books" / key).exists()


def test_novel_roundtrip_two_editions_and_originals(libraries):
    client, use = libraries
    root = use("from")
    raw = "第一章 起\n河水向西。\n第二章 承\n鸟儿向东。".encode()
    key = client.post("/api/books/import?filename=同名.txt", data=raw).json["key"]
    book = root / "books" / key
    toc = json.loads((book / "_state.json").read_bytes())["chapters"]
    chapter = toc[1]["url"]
    assert client.post(
        f"/api/books/{key}/progress", json=dict(idx=2, pct=63, chapter_url=chapter)
    ).json["ok"]
    marks = client.get(f"/api/books/{key}/text-search?q=鸟儿").json["items"]
    assert client.post(f"/api/books/{key}/bookmarks", json=dict(anchor=marks[0])).json[
        "ok"
    ]
    from engine.text_recovery import save_cleaned_cache

    filename = cache_key_of(chapter) + ".cache"
    text = (book / filename).read_text()
    save_cleaned_cache(str(book), filename, text, text + "\n补记。")
    keep = __import__("hashlib").sha256(chapter.encode()).hexdigest()
    (root / "novel_cleaning_exceptions.json").write_text(
        json.dumps({key: [keep], "another": ["NO OTHER BOOK"]})
    )
    work = dict(kind="novel", key=key, title="同名")
    client.post("/api/shelves", json=dict(op="add", id="later", item=work))
    hidden = client.post("/api/shelves", json=dict(op="create", name="私人藏书")).json["id"]
    revision = client.post("/api/shelves", json=dict(op="add", id=hidden, item=work)).json["revision"]
    assert client.post("/api/shelves", json=dict(op="visibility", id=hidden, revision=revision, hidden=True)).json["ok"]
    assert client.post("/api/reading-status", json=dict(item=work,status="paused",revision=0)).status_code == 200
    short = export(client, kind="novel", key=key)
    with ZipFile(BytesIO(short)) as archive:
        assert ".reclean-originals" not in archive.read("manifest.json").decode()
    package = export(client, kind="novel", key=key, originals="1")
    assert b"NO OTHER BOOK" not in package
    target = use("to")
    other = client.post(
        "/api/books/import?filename=同名.txt", data=b"another edition"
    ).json["key"]
    pending = stage(client, package)
    assert pending["status"] == "new" and not (target / "books" / key).exists()
    assert confirm(client, pending).status_code == 200
    assert client.get(f"/api/books/{key}/original").data == raw
    assert client.get(f"/api/books/{other}/original").data == b"another edition"
    assert client.get("/api/reading-status",query_string=work).json["status"] == "paused"
    assert client.get("/api/reading-status",query_string=dict(work,key=other)).json["status"] == "untracked"
    assert (target / "books" / key / filename).read_text() == text + "\n补记。"
    assert client.get(f"/api/books/{key}/progress").json["pct"] == 63
    assert len(client.get(f"/api/books/{key}/bookmarks").json["items"]) == 1
    assert (
        len(list((target / "books" / key / ".reclean-originals").glob("*.json"))) == 1
    )
    assert json.loads((target / "novel_cleaning_exceptions.json").read_bytes())[
        key
    ] == [keep]
    assert client.get("/api/shelves/later").json["total"] == 1
    assert client.get("/api/shelves").json["hidden_count"] == 1
    imported = next(group for group in client.get("/api/shelves?include_hidden=1").json["groups"]
                    if group["name"] == "私人藏书")
    assert imported["hidden"] and imported["count"] == 1
    assert client.post("/api/shelves", json=dict(op="visibility", id=imported["id"],
                       revision=imported["revision"], hidden=False)).json["ok"]
    repeat = stage(client, package)
    assert repeat["status"] == "identical" and confirm(client, repeat).json["ok"]
    assert client.get("/api/shelves").json["hidden_count"] == 0
    assert client.get("/api/shelves/later").json["total"] == 1
    (target / "books" / key / filename).write_text("新版")
    conflict = stage(client, package)
    assert (
        conflict["status"] == "conflict"
        and confirm(client, conflict).status_code == 409
    )
    assert (target / "books" / key / filename).read_text() == "新版"
    assert client.delete("/api/transfer/import/" + conflict["token"]).json["ok"]


def test_manga_transfer_keeps_skipped_chapter(libraries):
    from PIL import Image

    client, use = libraries
    use("from")
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for i in range(1, 5):
            page = BytesIO()
            Image.new("RGB", (24, 30), (50 * i, 0, 0)).save(page, format="PNG")
            archive.writestr(f"{i:02}/1.png", page.getvalue())
    original = stream.getvalue()
    key = client.post("/api/manga/import?filename=四话.cbz", data=original).json["key"]
    url = "/api/manga/local_cbz/" + key
    chapters = client.get(url).json["chapters"]
    for index in (0, 2):
        assert (
            client.post(
                "/api/manga/history",
                json=dict(
                    source="local_cbz",
                    comic_id=key,
                    idx=index,
                    chapter_id=chapters[index]["id"],
                    chapter_label=chapters[index]["name"],
                    pos="1",
                ),
            ).status_code
            == 200
        )
    mark = client.post(
        url + "/bookmarks", json={"chapter_id": chapters[2]["id"], "page": 1}
    ).json["id"]
    assert (
        client.post(url + "/bookmarks/" + mark, json={"note": "这里"}).status_code
        == 200
    )
    work = dict(kind="manga", key=key, source="local_cbz", title="四话", local=True)
    assert client.post("/api/reading-status", json=dict(item=work,status="paused",revision=0)).status_code == 200
    package = export(client, kind="manga", key=key, source="local_cbz")
    target = use("to")
    receipt = stage(client, package)
    assert receipt["status"] == "new"
    assert confirm(client, receipt).json["ok"]
    info = client.get(url + "?catalog=local").json
    assert [c["id"] for c in info["chapters"]] == [c["id"] for c in chapters]
    assert client.get(url + "/original").data == original
    assert len(json.loads((target / "manga" / "_library.json").read_bytes())) == 1
    rec = json.loads((target / "manga" / "_history.json").read_bytes())[
        "local_cbz:" + key
    ]
    assert set(rec["read_chapter_ids"]) == {chapters[i]["id"] for i in (0, 2)}
    assert client.get(url + "/bookmarks").json["items"][0]["note"] == "这里"
    assert client.get("/api/reading-status",query_string=work).json["status"] == "paused"
    assert client.post("/api/reading-status", json=dict(item=work,status="dropped",revision=1)).status_code == 200
    again = stage(client, package)
    assert again["status"] == "identical" and confirm(client, again).json["ok"]
    assert client.get("/api/reading-status",query_string=work).json["status"] == "dropped"


def test_mutation_and_interruption_before_publish(libraries, monkeypatch):
    from server import transfer_api

    client, use = libraries
    use("from")
    key = client.post("/api/books/import?filename=同名.txt", data=b"readable").json[
        "key"
    ]
    package = export(client, kind="novel", key=key)
    target = use("to")
    bad = bytearray(package)
    bad[bad.index(b"readable")] ^= 1
    assert client.post("/api/transfer/import", data=bytes(bad)).status_code == 400
    assert not list((target / ".transfers").iterdir())
    review = stage(client, package)
    with monkeypatch.context() as patch:

        def full(*args):
            raise OSError(28, "full")

        patch.setattr(transfer_api.os, "rename", full)
        assert confirm(client, review).status_code == 507
    assert not (target / "books" / key).exists()
    assert confirm(client, review).json["ok"]


def test_interrupted_after_publish_recovers_without_overwriting_progress(
    libraries, monkeypatch
):
    from server import transfer_data

    client, use = libraries
    use("source")
    key = client.post(
        "/api/books/import?filename=应急.txt", data="第一章 山\n山上。".encode()
    ).json["key"]
    source_progress = dict(idx=1, pct=17)
    client.post(f"/api/books/{key}/progress", json=source_progress)
    package = export(client, kind="novel", key=key)
    target = use("receiver")
    review = stage(client, package)
    with monkeypatch.context() as fault:

        def interrupted(meta):
            raise OSError(28, "full")

        fault.setattr(transfer_data, "restore_records", interrupted)
        assert confirm(client, review).status_code == 507
    assert (target / "books" / key / "original.txt").is_file()
    assert client.post(f"/api/books/{key}/progress", json=dict(idx=1, pct=74)).json[
        "ok"
    ]
    assert confirm(client, review).json["ok"]
    assert client.get(f"/api/books/{key}/progress").json["pct"] == 74
    fresh = stage(client, package)
    assert client.post(f"/api/books/{key}/progress", json=dict(idx=1, pct=80)).json[
        "ok"
    ]
    assert confirm(client, fresh).status_code == 409
    assert client.get(f"/api/books/{key}/progress").json["pct"] == 80


def test_old_copy_downloads_preserve_partial_pages_and_subscription(libraries):
    from server import manga_inbox

    client, use = libraries
    root = use("source") / "manga"
    primary = root / "downloads" / "copymanga" / "sample"
    legacy = root / "_cache" / "copymanga_web" / "sample"
    chapters = [
        dict(id="part", name="第41話", download_page_count=4),
        dict(id="last", name="第42話", download_page_count=3),
    ]
    for base, index in ((primary, 0), (legacy, 2)):
        (base / "part").mkdir(parents=True)
        (base / "part" / f"{index:04}.png").write_bytes(b"page" + bytes([index]))
        (base / "_info.json").write_text(
            json.dumps(dict(title="星", chapters=chapters))
        )
    (legacy / "part" / "_processed.json").write_text('{"version":2}')
    for directory in ["temporary", "last"]:
        (legacy / directory).mkdir()
        (legacy / directory / "0001.png").write_bytes(b"one")
    (legacy / "last" / "_processed.json").write_text('{"version":2}')
    (root / "_favorites.json").write_text(
        json.dumps(
            {"copymanga_web:sample": {"title": "星", "inbox_subscription": "follow"}}
        )
    )
    snapshot = manga_inbox.snapshot_path(
        root / "_favorites.json", "copymanga", "sample", "follow"
    )
    manga_inbox.save_snapshot(snapshot, "follow", chapters, 12, lambda name: name)
    raw = export(client, kind="manga", source="copymanga", key="sample")
    with ZipFile(BytesIO(raw)) as z:
        manifest = json.loads(z.read("manifest.json"))
        assert {row["name"] for row in manifest["files"]} == {
            "_info.json",
            "part/0000.png",
            "part/0002.png",
            "last/0001.png",
            "last/_processed.json",
        }
    target = use("target") / "manga"
    review = stage(client, raw)
    assert "subscription" in review["records"]
    assert confirm(client, review).json["ok"]
    info = json.loads((target / "downloads/copymanga/sample/_info.json").read_bytes())
    assert info["chapters"] == chapters
    transferred = manga_inbox.snapshot_path(
        target / "_favorites.json", "copymanga", "sample", "follow"
    )
    assert json.loads(transferred.read_bytes()) == json.loads(snapshot.read_bytes())
    original_index = (target / "_library.json").read_bytes()
    repeat = stage(client, raw)
    assert repeat["status"] == "identical" and confirm(client, repeat).json["ok"]
    assert (target / "_library.json").read_bytes() == original_index


def test_import_picks_up_a_file_chosen_while_the_page_is_loading(libraries, reader_browser):
    client, use = libraries
    base, page = reader_browser
    use("outgoing")
    imported = client.post("/api/books/import?filename=渡口.txt", data="第一章 春潮\n春潮渐涨。".encode())
    assert imported.status_code == 201
    raw = export(client, kind="novel", key=imported.json["key"])
    use("incoming")
    held = []
    page.route("**/book_transfer.js", lambda route: held.append(route), times=1)
    with page.expect_request(lambda req: req.url.endswith("/book_transfer.js")):
        page.goto(base + "/transfer", wait_until="commit")
    picker = page.get_by_label("选择转移包")
    picker.set_input_files(dict(name="渡口.wnbook", mimeType="application/octet-stream", buffer=raw))
    assert len(held) == 1
    held.pop().continue_()
    page.get_by_role("button", name="确认导入").wait_for(timeout=5000)
    assert "确认后加入本机书库" in page.get_by_role("status").inner_text()
    page.get_by_role("button", name="取消导入").click()
    assert not picker.input_value()


def test_chrome_transfer_download_cancel_and_open(libraries, reader_browser):
    client, use = libraries
    base, page = reader_browser
    use("outgoing")
    raw = "第一章 枝头\n鸟儿停在枝头。".encode()
    key = client.post("/api/books/import?filename=迁徙.txt", data=raw).json["key"]
    page.set_viewport_size(dict(width=390, height=760))
    page.goto(f"{base}/novel_detail?key={key}")
    open_novel_tools(page)
    page.get_by_role("link", name="转移这本书").click()
    page.get_by_label("包含清洗前的原文存档").check()
    with page.expect_download() as event:
        page.get_by_role("link", name="保存转移包").click()
    download = event.value
    assert download.suggested_filename.endswith(".wnbook")
    archive = download.path().read_bytes()
    assert ZipFile(BytesIO(archive)).testzip() is None
    target = use("incoming")
    page.goto(base + "/library")
    page.get_by_role("link", name="导入单书转移包").click()

    def choose():
        page.locator("#file").set_input_files(
            dict(
                name="重命名.wnbook",
                mimeType="application/octet-stream",
                buffer=archive,
            )
        )
        page.get_by_text("确认后加入本机书库。", exact=False).wait_for()

    choose()
    page.get_by_role("button", name="取消导入").click()
    assert not (target / "books" / key).exists()
    choose()
    page.get_by_role("button", name="确认导入").click()
    page.get_by_role("link", name="打开作品").click()
    page.wait_for_url("**/novel_detail?*")
    page.get_by_text("迁徙", exact=True).first.wait_for()
    assert client.get(f"/api/books/{key}/original").data == raw
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_downloaded_novel_source_cover_transfers_and_exports_offline(libraries, monkeypatch):
    from PIL import Image
    from engine import novel_cover
    client, use = libraries
    root = use('source')
    book = root / 'books' / 'lightnovel'
    book.mkdir(parents=True)
    url = 'https://example.org/cover.png'
    chapter = dict(name='初春', url='https://example.org/chapter/1')
    (book / '_state.json').write_text(json.dumps(dict(book=dict(name='轻小说', book_url='https://example.org/', cover=url),
                                                    chapters=[chapter], completed=[chapter['url']], failed={})))
    (book / (cache_key_of(chapter['url']) + '.cache')).write_text('春天来了。')
    raw = BytesIO()
    Image.new('RGB', (10, 18), 'green').save(raw, format='PNG')
    monkeypatch.setattr(novel_cover, '_fetch', lambda address: raw.getvalue())
    assert client.post('/api/books/lightnovel/epub/cover').json['ok']
    stale = novel_cover.cache_name('https://example.org/previous-cover.jpg')
    (book / stale).write_bytes(b'old')
    package = export(client, kind='novel', key='lightnovel')
    target = use('destination')
    assert confirm(client, stage(client, package)).json['ok']
    assert not (target / 'books/lightnovel' / stale).exists()
    def offline(*args):
        pytest.fail('离线导出不应重新获取封面')
    monkeypatch.setattr(novel_cover, '_fetch', offline)
    endpoint = '/api/books/lightnovel/epub'
    report = client.get(endpoint + '/preview').json
    assert report['has_cover'] and report['image_file_count'] == 1
    response = client.get(endpoint, query_string=dict(revision=report['revision']))
    with ZipFile(BytesIO(response.data)) as saved:
        filename, = [name for name in saved.namelist() if name.startswith('EPUB/assets/')]
        assert saved.read(filename) == raw.getvalue()
    response.close()


def test_personal_comic_cover_and_text_transfer_without_overwriting_local_edits(libraries):
    from PIL import Image
    from server import manga_metadata
    client, use = libraries
    use("from")
    png = BytesIO()
    Image.new("RGB", (27, 39), (44, 81, 126)).save(png, format="PNG")
    cover = png.getvalue()
    book = BytesIO()
    with ZipFile(book, "w") as archive:
        archive.writestr("1/1.png", cover)
    key = client.post("/api/manga/import?filename=航运图志.cbz", data=book.getvalue()).json["key"]
    url = f"/api/manga/local_cbz/{key}/personal-metadata"
    edited = client.post(url, data={"revision": "0", "title": "航运档案", "description": "港区实地记录",
                    "cover_file": (BytesIO(cover), "port.png")})
    assert edited.status_code == 200, edited.data

    def package():
        return export(client, kind="manga", source="local_cbz", key=key)

    raw = package()
    use("to")
    pending = stage(client, raw)
    assert "display" in pending["records"] and confirm(client, pending).json["ok"]
    target = client.get(url).json
    assert target["title"] == "航运档案" and target["description"] == "港区实地记录"
    assert client.get(target["cover"]).data == cover
    restored = manga_metadata.record_path("local_cbz", key)
    assert restored.is_file()
    cleared = client.post(url, data={"revision": str(target["revision"]),
                              "title": "", "description": "", "remove_cover": "1"}, content_type="multipart/form-data")
    assert cleared.status_code == 200, cleared.data
    after_clear = restored.read_bytes()
    repeat = stage(client, raw)
    assert repeat["status"] == "identical" and "display" in repeat["conflicts"]
    assert confirm(client, repeat).json["ok"] and restored.read_bytes() == after_clear
    assert not client.get(url).json["cover"]

    # Replay a package with valid content checksums but a personal record for a different edition.
    altered = BytesIO()
    with ZipFile(BytesIO(raw)) as source, ZipFile(altered, "w") as dest:
        for filename in source.namelist():
            body = source.read(filename)
            if filename == "manifest.json":
                manifest = json.loads(body)
                manifest["personal"]["display"]["comic_id"] = "different"
                body = json.dumps(manifest).encode()
            dest.writestr(filename, body)
    use("third")
    assert client.post("/api/transfer/import", data=altered.getvalue()).status_code == 400
    assert not manga_metadata.record_path("local_cbz", key).exists()


@pytest.mark.parametrize("tamper", [False, True])
def test_transfer_publisher_topics_are_bound_to_the_epub_original(libraries, tamper):
    from test_content_evidence_imports import edition

    client, use = libraries
    root = use("from")
    package = edition("<d:subject>海岸测绘</d:subject>")
    key = client.post("/api/books/import?filename=archive.epub", data=package).json["key"]
    metadata = root / "books" / key / "_state.json"
    if tamper:
        state = json.loads(metadata.read_bytes())
        state["book"]["content_topics"][0]["topic"] = "失实的题材"
        metadata.write_text(json.dumps(state), encoding="utf-8")
    transfer = export(client, kind="novel", key=key)
    destination = use("to")
    if tamper:
        assert client.post("/api/transfer/import", data=transfer).status_code == 400
        assert not (destination / "books" / key).exists()
    else:
        assert confirm(client, stage(client, transfer)).status_code == 200
        assert client.get("/api/books/" + key).json["content_topics"] == [
            {"origin": "publisher", "topic": "海岸测绘"}]
