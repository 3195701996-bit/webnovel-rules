"""Isolated restore paths. Check actual media, disk identities, and upstream traffic."""

import hashlib
import json
import os
import socket
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from test_auto_backups import disk_full
from test_book_transfer import confirm, export, stage
from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_cbz_import import archive, png
from test_manga_personal_metadata import save as set_metadata
from test_private_book_transfer import configure_ui, send, settings
from test_private_book_transfer import dav as dav  # noqa: PLC0414
from test_reading_position_web import api_response, button, open_recovery
from test_reading_sync import enable, ok
from test_reading_sync import export as sync_export

from engine import config, reading_sync
from server import manga_api


@pytest.fixture(autouse=True)
def local_only(monkeypatch, reader_browser):
    attempts = []
    connect = socket.socket.connect
    resolve = socket.getaddrinfo

    def check(host):
        if host not in ("localhost", "127.0.0.1", "::1"):
            attempts.append(host)
            raise OSError("offline fixture")

    def guarded_connect(sock, address):
        if isinstance(address, tuple):
            check(address[0])
        return connect(sock, address)

    def guarded_resolve(host, *args, **kwargs):
        check(host)
        return resolve(host, *args, **kwargs)

    def cover_fetch(source, key, url, **kwargs):
        check(urlsplit(url).hostname)

    base, page = reader_browser

    def browser_request(request):
        url = urlsplit(request.url)
        if url.scheme in ("http", "https") and url.netloc != urlsplit(base).netloc:
            attempts.append(url.hostname)

    page.on("request", browser_request)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_resolve)
    monkeypatch.setattr(manga_api, "_fetch_cover_to_local", cover_fetch)
    yield
    assert attempts == []


def files_at(root):
    return {
        p.relative_to(root).as_posix(): (
            hashlib.sha256(p.read_bytes()).hexdigest(),
            p.stat().st_ino,
            p.stat().st_mtime_ns,
        )
        for p in root.rglob("*")
        if p.is_file()
    }


def digest(data):
    return hashlib.sha256(data).hexdigest()


def response_bytes(client, url):
    with client.get(url) as response:
        assert response.status_code == 200, (url, response.status_code)
        return response.data


def comic(client, colors):
    panels = [png(color) for color in colors]
    raw = archive([(f"测线{n}/01.png", panel) for n, panel in enumerate(panels, 1)])
    result = ok(client.post("/api/manga/import?filename=港区测线.cbz", data=raw))
    work = {"kind": "manga", "source": "local_cbz", "key": result["key"]}
    return work, raw, panels


def api(work):
    return "/api/manga/" + work["source"] + "/" + work["key"]


def directory(root, work):
    return root / "manga/downloads" / work["source"] / work["key"]


def verify_comic(client, work, raw, panels):
    url = api(work)
    assert digest(response_bytes(client, url + "/original")) == digest(raw)
    chapters = ok(client.get(url + "?catalog=local"))["chapters"]
    assert len(chapters) == len(panels)
    for chapter, panel in zip(chapters, panels):
        pages = ok(
            client.get(url + "/chapter/" + chapter["id"] + "/urls?catalog=local")
        )["images"]
        assert len(pages) == 1 and digest(
            response_bytes(client, pages[0]["url"])
        ) == digest(panel)
    return chapters


def mark(client, work, chapter, index):
    ok(
        client.post(
            "/api/manga/history",
            json={
                "source": work["source"],
                "comic_id": work["key"],
                "chapter_id": chapter["id"],
                "chapter_label": chapter["name"],
                "title": "港区测线",
                "idx": index,
                "pos": chapter["name"] + " P1",
            },
        )
    )


def record(client, work):
    return ok(
        client.get(
            "/api/manga/history",
            query_string={"source": work["source"], "comic_id": work["key"]},
        )
    )["history"][0]


def test_082_new_work_gets_its_only_cached_source_cover(libraries, dav, reader_browser):
    client, use = libraries
    origin = use("origin")
    work = {"kind": "manga", "source": "copymanga", "key": "harbour-m1"}
    book = directory(origin, work)
    cover_url = "https://charts.invalid/unchanged.png"
    cover, panel = png("teal"), png("gold")
    # Cover was cached while browsing; a later download used the permanent directory.
    cached = origin / "manga/_cache/copymanga_web" / work["key"]
    cached.mkdir(parents=True)
    (book / "survey").mkdir(parents=True)
    (book / "survey/0000.png").write_bytes(panel)
    (book / "_info.json").write_text(
        json.dumps(
            {
                "title": "港区测线",
                "cover": cover_url,
                "chapters": [
                    {"id": "survey", "name": "首测", "download_page_count": 1}
                ],
            }
        )
    )
    old_package = export(client, **work)
    (cached / "cover.png").write_bytes(cover)
    before = files_at(cached)
    old_preview = stage(client, old_package)
    assert (
        old_preview["status"] == "identical" and confirm(client, old_preview).json["ok"]
    )
    assert files_at(cached) == before
    assert response_bytes(client, api(work) + "/cover?catalog=local") == cover
    remote = (
        "/api/private-files/"
        + ok(client.post("/api/private-files", json=settings(dav)))["id"]
    )
    name = ok(send(client, remote, **work))["name"]
    if directory_for_android := os.environ.get("WR_M1_PACKAGE_DIR"):
        with (Path(directory_for_android) / name).open("xb") as fixture:
            fixture.write(dav.files[name])
    assert files_at(cached) == before
    target = use("target")
    other, original, pages = comic(client, ["aqua", "gray"])
    other_before = files_at(directory(target, other))
    base, page = reader_browser
    configure_ui(page, base, dav)
    retrieve = button(page, "取回 · " + name)
    with page.expect_response(lambda r: r.url.endswith("/fetch")) as fetched:
        retrieve.click()
    assert fetched.value.json()["review"]["status"] == "new"
    assert not directory(target, work).exists()
    publish = button(page, "确认导入转移包")
    with page.expect_response(lambda r: r.url.endswith("/import")) as imported:
        publish.click()
    assert imported.value.ok
    assert response_bytes(client, api(work) + "/cover?catalog=local") == cover
    images = ok(client.get(api(work) + "/chapter/survey/urls?catalog=local"))["images"]
    assert response_bytes(client, images[0]["url"]) == panel
    restored = files_at(directory(target, work))
    with page.expect_response(lambda r: r.url.endswith("/fetch")) as fetched:
        retrieve.click()
    assert fetched.value.json()["review"]["status"] == "identical"
    with page.expect_response(lambda r: r.url.endswith("/import")) as imported:
        publish.click()
    assert imported.value.ok
    assert files_at(directory(target, work)) == restored

    # Same source URL, genuinely different local bytes. Refuse to replace the receiver's copy.
    use("origin")
    (cached / "cover.png").write_bytes(png("orchid"))
    (book / "cover.png").write_bytes(
        b""
    )  # Unfinished download; the reader still uses the cached image.
    changed = export(client, **work)
    use("target")
    conflict = stage(client, changed)
    assert (
        conflict["status"] == "conflict"
        and confirm(client, conflict).status_code == 409
    )
    assert files_at(directory(target, work)) == restored
    assert response_bytes(client, api(work) + "/cover?catalog=local") == cover
    assert files_at(directory(target, other)) == other_before
    verify_comic(client, other, original, pages)
    dav.shutdown()
    dav.server_close()
    read_panel(reader_browser, work, "首测", panel)
    read_panel(reader_browser, other, "测线2", pages[1])
    use("empty-for-revised-cover")
    receipt = stage(client, changed)
    assert receipt["status"] == "new"
    ok(confirm(client, receipt))
    assert response_bytes(client, api(work) + "/cover?catalog=local") == png("orchid")
    read_panel(reader_browser, work, "首测", panel)


def detail_url(browser, work):
    base, _ = browser
    return f"{base}/manga_detail?source={work['source']}&id={work['key']}&catalog=local"


def read_panel(browser, work, title, expected):
    """Open from the local catalogue and compare the decoded pixels to the authored page."""
    from io import BytesIO

    from PIL import Image

    _, page = browser
    page.goto(detail_url(browser, work))
    page.locator(".chap-item").filter(has_text=title).click()
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    pixels = page.locator("#stage img").first.evaluate("""img => {
        const canvas = document.createElement('canvas')
        canvas.width = img.naturalWidth
        canvas.height = img.naturalHeight
        const ctx = canvas.getContext('2d')
        ctx.drawImage(img, 0, 0)
        return Array.from(ctx.getImageData(0, 0, canvas.width, canvas.height).data)
    }""")
    with Image.open(BytesIO(expected)) as image:
        assert digest(bytes(pixels)) == digest(image.convert("RGBA").tobytes())


@pytest.mark.parametrize(
    "custom", [False, True], ids=["original-cover", "local-cover-edit"]
)
def test_081_rewind_and_sparse_reads_preserve_receiver_media(
    libraries, reader_browser, custom
):
    client, use = libraries
    use("sender")
    work, raw, panels = comic(client, [(n * 7, 40, 180) for n in range(30)])
    chapters = verify_comic(client, work, raw, panels)
    secret = reading_sync.new_secret()
    enable(client, "源端", secret)
    mark(client, work, chapters[29], 29)
    mark(client, work, chapters[11], 11)
    incoming = sync_export(client, work)

    root = use("receiver")
    assert (
        ok(client.post("/api/manga/import?filename=港区测线.cbz", data=raw))["key"]
        == work["key"]
    )
    mark(client, work, chapters[6], 6)
    mark(client, work, chapters[29], 29)
    expected_cover = panels[0]
    if custom:
        expected_cover = png("orange")
        ok(
            set_metadata(
                client,
                0,
                {"title": "", "description": ""},
                expected_cover,
                api(work) + "/personal-metadata",
            )
        )
    cover = ok(client.get(api(work) + "?catalog=local"))["cover_view"]
    assert response_bytes(client, cover) == expected_cover
    before = files_at(directory(root, work))
    base, page = reader_browser
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="私人阅读备份").click()
    page.get_by_label("本机名称").fill("收端")
    page.locator("#secret").fill(secret)
    button(page, "启用私人备份").click()
    expect(page.get_by_role("status")).to_have_text("已启用本机私人备份")
    page.get_by_label("本机作品").select_option(
        label="港区测线 · local_cbz / " + work["key"]
    )
    page.get_by_label("选择本人的备份文件").set_input_files(
        {
            "name": "测线.wrreading",
            "mimeType": "application/octet-stream",
            "buffer": incoming.encode(),
        }
    )
    button(page, "预览导入").click()
    page.get_by_label("处理方式").select_option("file")
    assert record(client, work)["chapter_id"] == chapters[29]["id"]
    with page.expect_response(
        lambda r: r.url.endswith("/reading-sync/apply")
    ) as applied:
        button(page, "确认导入").click()
    assert applied.value.ok
    history = record(client, work)
    assert history["chapter_id"] == chapters[11]["id"]
    assert set(history["read_chapter_ids"]) == {chapters[i]["id"] for i in (6, 11, 29)}
    for _ in range(2):
        button(page, "预览导入").click()
        expect(page.locator("#counts")).to_contain_text("待选择 0 条")
        with page.expect_response(
            lambda r: r.url.endswith("/reading-sync/apply")
        ) as replay:
            button(page, "确认导入").click()
        assert replay.value.json()["applied"] == 0
        assert record(client, work) == history
    assert before == files_at(directory(root, work))
    assert ok(client.get(api(work) + "?catalog=local"))["cover_view"] == cover
    assert response_bytes(client, cover) == expected_cover
    verify_comic(client, work, raw, panels)
    read_panel(reader_browser, work, chapters[11]["name"], panels[11])


@pytest.mark.parametrize("replace_cover", [False, True], ids=["unchanged", "changed"])
def test_083_restore_cover_and_open_offline(
    libraries, reader_browser, monkeypatch, tmp_path, replace_cover
):
    from server.manga_metadata import record_path

    client, use = libraries
    root = use("backup")
    sources = tmp_path / "installed-sources"
    sources.mkdir()
    monkeypatch.setattr(config, "SOURCES_DIR", str(sources))
    work, raw, panels = comic(client, ["navy", "gold", "maroon"])
    chapters = verify_comic(client, work, raw, panels)
    mark(client, work, chapters[0], 0)
    url = api(work)
    cover = png("teal")
    ok(
        set_metadata(
            client,
            0,
            {"title": "", "description": ""},
            cover,
            url + "/personal-metadata",
        )
    )
    cover_url = ok(client.get(url + "?catalog=local"))["cover_view"]
    assert response_bytes(client, cover_url) == cover
    before = files_at(directory(root, work))
    cover_record = record_path(work["source"], work["key"])
    original_stat = cover_record.stat()
    base, page = reader_browser
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="自动备份与恢复").click()
    button(page, "立即备份").click()
    expect(page.get_by_role("status")).to_have_text("备份已保存")
    point = ok(client.get("/api/backups"))["last_success"]["id"]
    mark(client, work, chapters[2], 2)
    if replace_cover:
        newer = png("salmon")
        ok(
            set_metadata(
                client,
                1,
                {"title": "", "description": ""},
                newer,
                url + "/personal-metadata",
            )
        )
        newer_url = ok(client.get(url + "?catalog=local"))["cover_view"]
        assert newer_url != cover_url and response_bytes(client, newer_url) == newer

    with monkeypatch.context() as patch:
        disk_full(patch, sources)
        button(page, "立即备份").click()
        expect(page.locator("#failure")).to_contain_text("空间不足")
    assert ok(client.get("/api/backups"))["last_success"]["id"] == point
    page.get_by_label("选择恢复点").select_option(point)
    button(page, "恢复所选备份").click()
    button(page.get_by_role("dialog"), "确认恢复这个版本").click()
    expect(page.get_by_role("status")).to_contain_text("已恢复")
    history = record(client, work)
    assert history["chapter_id"] == chapters[0]["id"] and history[
        "read_chapter_ids"
    ] == [chapters[0]["id"]]
    restored = ok(client.get(url + "?catalog=local"))
    assert (
        restored["cover_view"] == cover_url
        and response_bytes(client, cover_url) == cover
    )
    assert response_bytes(client, restored["original_cover"]) == panels[0]
    if not replace_cover:
        current = cover_record.stat()
        assert (current.st_ino, current.st_mtime_ns) == (
            original_stat.st_ino,
            original_stat.st_mtime_ns,
        )
    assert files_at(directory(root, work)) == before
    verify_comic(client, work, raw, panels)
    read_panel(reader_browser, work, chapters[1]["name"], panels[1])


def test_129_same_title_explicit_position_preserves_both_editions(
    libraries, reader_browser
):
    client, use = libraries
    root = use("editions")
    old, old_raw, old_panels = comic(client, ["brown", "green"])
    target, raw, panels = comic(client, ["pink", "blue"])
    assert old["key"] != target["key"]
    old_chapters = verify_comic(client, old, old_raw, old_panels)
    chapters = verify_comic(client, target, raw, panels)
    mark(client, old, old_chapters[1], 1)
    mark(client, target, chapters[0], 0)
    baseline = [files_at(directory(root, w)) for w in (old, target)]
    old_record = record(client, old)
    _, page = reader_browser
    page.goto(detail_url(reader_browser, target))
    dialog = open_recovery(page, "manga")
    button(
        dialog.locator("article").filter(has_text=old["key"]), "选择此旧版本"
    ).click()
    button(
        dialog.locator("article").filter(has_text=chapters[1]["name"]), "选择此章"
    ).click()
    dialog.get_by_label("旧章内位置").check()
    assert record(client, target)["chapter_id"] == chapters[0]["id"]
    with api_response(page, "apply") as applied:
        button(dialog, "确认使用此位置").click()
    assert applied.value.ok
    current = record(client, target)
    assert current["chapter_id"] == chapters[1]["id"] and current[
        "read_chapter_ids"
    ] == [chapters[0]["id"]]
    assert record(client, old) == old_record
    for w, original, pages, snapshot in zip(
        (old, target), (old_raw, raw), (old_panels, panels), baseline
    ):
        detail = ok(client.get(api(w) + "?catalog=local"))
        assert (
            detail["title"] == "港区测线"
            and response_bytes(client, detail["cover_view"]) == pages[0]
        )
        verify_comic(client, w, original, pages)
        assert files_at(directory(root, w)) == snapshot
        read_panel(reader_browser, w, detail["chapters"][1]["name"], pages[1])
