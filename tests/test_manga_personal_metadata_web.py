"""Exercise personal manga metadata through Chrome and the isolated Flask routes."""

import json
import time
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

from manga_detail_web_actions import open_manga_tools, close_manga_tools

import pytest
from flask import request, request_started
from PIL import Image

expect = pytest.importorskip("playwright.sync_api").expect

TITLE = "港口测绘手记"
DESCRIPTION = "关于潮位、航道和测绘方法的记录。"
DISPLAY = "港区图志 · 个人校订"
SOURCE_COVER = "https://survey.example.invalid/harbor.png"


def png(color):
    stream = BytesIO()
    Image.new("RGB", (64, 88), color).save(stream, format="PNG")
    return stream.getvalue()


@pytest.fixture
def comic(request, isolated_comic_library, monkeypatch):
    from server import manga_api, state

    client, root = isolated_comic_library
    if request.param == "local":
        source = "local_cbz"
        stream = BytesIO()
        with ZipFile(stream, "w") as cbz:
            cbz.writestr("chart.png", png("#46786d"))
            cbz.writestr(
                "ComicInfo.xml",
                f"<ComicInfo><Title>{TITLE}</Title>"
                f"<Summary>{DESCRIPTION}</Summary></ComicInfo>",
            )
        response = client.post(
            "/api/manga/import?filename=survey.cbz", data=stream.getvalue()
        )
        assert response.status_code == 201
        cid = response.json["key"]
        # The test runner disables the library scan worker. Verify this CBZ on disk.
        monkeypatch.setitem(
            state._manga_lib_stats,
            state._manga_stats_skey(source, cid),
            state._manga_stats_compute_entry(source, cid),
        )
    else:
        source, cid = "xkcd", "harbor-024"
        # Supply a fresh source catalog on disk. Any unexpected adapter method fails.
        monkeypatch.setattr(
            manga_api, "_manga_adapter", lambda _: SimpleNamespace(name="测绘志")
        )
        directory = root / "_cache" / source / cid
        directory.mkdir(parents=True)
        (directory / "_info_full.json").write_text(
            json.dumps(
                {
                    "ts": time.time(),
                    "data": {
                        "title": TITLE,
                        "description": DESCRIPTION,
                        "cover": SOURCE_COVER,
                        "chapters": [{"id": "chart", "name": "航道测量"}],
                    },
                }
            ),
            encoding="utf-8",
        )
    base = f"/api/manga/{source}/{cid}"
    detail = f"/manga_detail?source={source}&id={cid}"
    if source == "local_cbz":
        detail += "&catalog=local"
    return client, base, detail


@pytest.fixture
def wire():
    import app

    writes = []

    def capture(sender, **kwargs):
        if request.path.endswith("/personal-metadata") and request.method == "POST":
            writes.append(
                (
                    request.mimetype,
                    request.form.to_dict(flat=False),
                    {key: value.filename for key, value in request.files.items()},
                )
            )

    with request_started.connected_to(capture, app.app):
        yield writes


def open_editor(page):
    open_manga_tools(page)
    page.get_by_role("button", name="编辑漫画资料").click()
    editor = page.get_by_role("dialog", name="编辑漫画资料")
    expect(editor.get_by_role("button", name="保存", exact=True)).to_be_enabled()
    return editor


def submit(editor, page, endpoint, expected=200):
    with page.expect_response(
        lambda r: r.url.endswith(endpoint) and r.request.method == "POST"
    ) as received:
        editor.get_by_role("button", name="保存", exact=True).click()
    assert received.value.status == expected
    if expected == 200:
        expect(editor).to_be_hidden()
        return
    return received.value.json()


def decoded(image):
    image.scroll_into_view_if_needed()
    expect(image).to_be_visible()
    image.evaluate("""img => Promise.race([img.decode(), new Promise((_, reject) =>
        setTimeout(() => reject(new Error('封面解码超时 ' + img.currentSrc)), 8000))])""")
    assert image.evaluate("img => img.naturalWidth > 0 && img.naturalHeight > 0")


def check_card(page, selector, title, cover):
    card = page.locator(selector).filter(has_text=title)
    expect(card).to_have_count(1)
    image = card.locator("img")
    expect(image).to_have_attribute("src", cover)
    decoded(image)


@pytest.mark.parametrize(
    "width,comic", [(1280, "online"), (360, "local")], indirect=["comic"]
)
def test_edit_replace_reopen_and_restore(reader_browser, comic, wire, width, tmp_path):
    client, api, detail = comic
    base, page = reader_browser
    endpoint = api + "/personal-metadata"
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on(
        "console",
        lambda msg: (
            errors.append(msg.text) if msg.type in ("error", "warning") else None
        ),
    )
    page.route(
        SOURCE_COVER, lambda r: r.fulfill(content_type="image/png", body=png("#46786d"))
    )
    page.set_viewport_size({"width": width, "height": 780})
    page.goto(base + detail)
    expect(page.locator("#title")).to_have_text(TITLE)
    expect(page.locator("#desc")).to_have_text(DESCRIPTION)
    assert page.title() == TITLE + " · 漫画详情"
    original_cover = page.locator("#cover").get_attribute("src")
    editor = open_editor(page)
    title = editor.get_by_label("个人显示名")
    description = editor.get_by_label("简介")
    file_input = editor.locator("input[type=file]")
    expect(title).to_have_value("")
    expect(title).to_have_attribute("placeholder", TITLE)
    expect(description).to_have_value("")
    expect(description).to_have_attribute("placeholder", DESCRIPTION)
    title.fill(DISPLAY)
    description.fill("测量日期已校订。")
    data = png("#234e68")
    file_input.set_input_files(
        {"name": "封面.png", "mimeType": "image/png", "buffer": data}
    )
    decoded(editor.get_by_alt_text("封面预览"))
    assert editor.evaluate("""el => el.scrollWidth <= el.clientWidth &&
        [...el.querySelectorAll('label, input, textarea, button')].filter(x => x.getClientRects().length)
        .every(x => x.getBoundingClientRect().right <= innerWidth && x.getBoundingClientRect().left >= 0)""")
    page.screenshot(path=tmp_path / f"editor-{width}.png")
    submit(editor, page, endpoint)
    assert wire[-1] == (
        "multipart/form-data",
        {"revision": ["0"], "title": [DISPLAY], "description": ["测量日期已校订。"]},
        {"cover_file": "封面.png"},
    )
    custom = client.get(endpoint).json
    assert custom["revision"] > 0
    assert client.get(custom["cover"]).data == data
    expect(page.locator("#title")).to_have_text(DISPLAY)
    expect(page.locator("#desc")).to_have_text("测量日期已校订。")
    expect(page.locator("#cover")).to_have_attribute("src", custom["cover"])
    page.get_by_role("button", name="查看完整封面").click()
    decoded(page.get_by_role("img", name="完整封面"))
    page.keyboard.press("Escape")

    editor = open_editor(page)
    expect(title).to_have_value(DISPLAY)
    expect(description).to_have_value("测量日期已校订。")
    expect(title).to_have_attribute("placeholder", TITLE)
    expect(description).to_have_attribute("placeholder", DESCRIPTION)
    expect(editor.get_by_alt_text("封面预览")).to_have_attribute("src", custom["cover"])
    editor.get_by_role("button", name="恢复全部原始资料").click()
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="编辑漫画资料")).to_be_focused()
    assert len(wire) == 1 and client.get(endpoint).json == custom
    editor = open_editor(page)
    # Text-only edits preserve the previous custom cover and send no empty file.
    description.fill("")
    submit(editor, page, endpoint)
    assert wire[-1][1] == {
        "revision": [str(custom["revision"])],
        "title": [DISPLAY],
        "description": [""],
    }
    assert wire[-1][2] == {}
    expect(page.locator("#desc")).to_have_text(DESCRIPTION)
    expect(page.locator("#cover")).to_have_attribute("src", custom["cover"])

    editor = open_editor(page)
    editor.get_by_role("button", name="恢复原封面").click()
    replacement = png("#814a3c")
    file_input.set_input_files(
        {"name": "修订.png", "mimeType": "image/png", "buffer": replacement}
    )
    submit(editor, page, endpoint)
    changed = client.get(endpoint).json
    assert "remove_cover" not in wire[-1][1] and wire[-1][2] == {
        "cover_file": "修订.png"
    }
    assert client.get(changed["cover"]).data == replacement
    expect(page.locator("#cover")).to_have_attribute("src", changed["cover"])
    if "catalog=local" in detail:
        page.route(
            "**/api/manga/favorites/check-updates",
            lambda r: r.fulfill(json={"ok": True, "started": 0}),
        )
        page.goto(base + "/library?tab=downloaded")
        check_card(page, "#manga-books article", DISPLAY, changed["cover"])
        page.get_by_role("navigation", name="书架视图").get_by_text("收藏", exact=True).click()
        check_card(page, "#favorite-manga-books article", DISPLAY, changed["cover"])
        # A second editor changes only the cover after both shelf views have shown the first cover.
        other = client.post(
            endpoint,
            data={
                "title": DISPLAY,
                "description": "",
                "revision": str(changed["revision"]),
                "cover_file": (BytesIO(data), "survey.png"),
            },
        )
        assert other.status_code == 200
        changed = client.get(endpoint).json
        page.locator("#btn-favorite-manga-refresh").click()
        check_card(page, "#favorite-manga-books article", DISPLAY, changed["cover"])
        page.get_by_role("navigation", name="书架视图").get_by_text("已下载", exact=True).click()
        page.locator("#btn-manga-refresh").click()
        check_card(page, "#manga-books article", DISPLAY, changed["cover"])
        page.goto(base + "/manga")
        page.locator("#tab-fav").click()
        check_card(page, "#fav-list .manga-card", DISPLAY, changed["cover"])
        page.goto(base + "/library?tab=favorites")
        page.locator("#favorite-manga-books").get_by_role(
            "link", name="本地目录"
        ).click()
        expect(page.locator("#title")).to_have_text(DISPLAY)

    editor = open_editor(page)
    editor.get_by_role("button", name="恢复全部原始资料").click()
    submit(editor, page, endpoint)
    assert wire[-1][1] == {
        "revision": [str(changed["revision"])],
        "title": [""],
        "description": [""],
        "remove_cover": ["1"],
    }
    assert wire[-1][2] == {}
    expect(page.locator("#title")).to_have_text(TITLE)
    expect(page.locator("#desc")).to_have_text(DESCRIPTION)
    if original_cover:
        expect(page.locator("#cover")).to_have_attribute("src", original_cover)
        decoded(page.locator("#cover"))
    else:
        expect(page.locator("#cover")).to_be_hidden()
    assert client.get(endpoint).json["cover"] == ""
    assert not errors


@pytest.mark.parametrize("comic", ["online"], indirect=True)
def test_failed_validation_conflict_and_cancel(reader_browser, comic, wire):
    client, api, detail = comic
    endpoint = api + "/personal-metadata"
    base, page = reader_browser
    page.route(
        SOURCE_COVER, lambda r: r.fulfill(content_type="image/png", body=png("#46786d"))
    )
    page.set_viewport_size({"width": 320, "height": 640})
    page.goto(base + detail)
    editor = open_editor(page)
    title = editor.get_by_label("个人显示名")
    title.fill("待保存修订")
    editor.locator("input[type=file]").set_input_files(
        {"name": "broken.png", "mimeType": "image/png", "buffer": b"invalid image"}
    )
    response = submit(editor, page, endpoint, 400)
    expect(editor.get_by_role("status")).to_contain_text(response["error"])
    expect(editor.get_by_role("status")).to_contain_text("400")
    expect(title).to_have_value("待保存修订")
    assert client.get(endpoint).json == {
        "title": "",
        "description": "",
        "cover": "",
        "revision": 0,
    }
    editor.get_by_role("button", name="恢复原封面").click()
    other = client.post(
        endpoint,
        content_type="multipart/form-data",
        data={"title": "另一个窗口的修订", "description": "", "revision": "0"},
    )
    assert other.status_code == 200
    response = submit(editor, page, endpoint, 409)
    expect(editor.get_by_role("status")).to_contain_text(response["error"])
    expect(editor.get_by_role("status")).to_contain_text("409")
    expect(title).to_have_value("待保存修订")
    expect(editor.get_by_role("button", name="保存", exact=True)).to_be_disabled()
    editor.get_by_role("button", name="放弃草稿并读取最新资料").click()
    expect(title).to_have_value("另一个窗口的修订")
    title.fill("取消这次修改")
    editor.get_by_role("button", name="取消").click()
    expect(editor).to_be_hidden()
    assert len(wire) == 3 and client.get(endpoint).json == other.json


@pytest.mark.parametrize("comic", ["online"], indirect=True)
@pytest.mark.parametrize(
    "legacy_cover", [False, True], ids=["source-cover", "resolved-display-cover"]
)
def test_favorite_and_download_post_source_fields(
    reader_browser, comic, monkeypatch, legacy_cover
):
    from server import manga_api

    client, api, detail = comic
    result = client.post(
        api + "/personal-metadata",
        data={
            "revision": "0",
            "title": DISPLAY,
            "description": "",
            "cover_file": (BytesIO(png("#254c69")), "survey.png"),
        },
    )
    assert result.status_code == 200
    monkeypatch.setattr(
        manga_api._manga_dl, "start", lambda *args, **kwargs: ("job", "queued")
    )
    base, page = reader_browser
    expected_cover = SOURCE_COVER
    if legacy_cover:
        # An older payload can carry an absolute display URL under a reverse proxy.
        older = client.get(api).json
        older.pop("original_cover")
        older["cover"] = "https://library.example.invalid" + result.json["cover"]
        page.route("**" + api, lambda r: r.fulfill(json=older))
        expected_cover = ""
    page.on("dialog", lambda d: d.accept())
    page.goto(base + detail)
    expect(page.locator("#cover")).to_have_attribute("src", result.json["cover"])
    with page.expect_response(
        lambda r: r.url.endswith("/favorites") and r.request.method == "POST"
    ) as add:
        page.locator(".op-fav").click()
    assert add.value.ok
    assert add.value.request.post_data_json == {
        "source": "xkcd",
        "comic_id": "harbor-024",
        "title": TITLE,
        "cover": expected_cover,
    }
    page.route(
        "**" + api + "/check-update",
        lambda r: r.fulfill(
            json={
                "ok": True,
                "missing_ids": ["chart"],
                "missing_count": 1,
                "missing": [{"id": "chart", "name": "航道测量"}],
            }
        ),
    )
    open_manga_tools(page)
    page.get_by_role("button", name="检查更新", exact=True).click()
    payload = {"title": TITLE, "cover": expected_cover, "chapters": ["chart"]}
    with page.expect_response("**" + api + "/download") as partial:
        page.get_by_role("button", name="下载缺失章节（1）").click()
    assert partial.value.ok and partial.value.request.post_data_json == payload
    close_manga_tools(page)
    page.locator("#dl-btn").click()
    with page.expect_response("**" + api + "/download") as full:
        page.get_by_role("button", name="开始下载", exact=True).click()
    assert full.value.ok and full.value.request.post_data_json == payload


@pytest.mark.parametrize("comic", ["local"], indirect=True)
def test_editor_read_failure_can_retry_without_a_write(reader_browser, comic, wire):
    client, api, detail = comic
    base, page = reader_browser
    page.goto(base + detail)
    page.route(
        "**" + api + "/personal-metadata",
        lambda r: r.fulfill(status=503, json={"error": "资料暂不可读"}),
        times=1,
    )
    open_manga_tools(page)
    page.get_by_role("button", name="编辑漫画资料").click()
    editor = page.get_by_role("dialog", name="编辑漫画资料")
    expect(editor.get_by_role("status")).to_contain_text("资料暂不可读")
    expect(editor.get_by_label("个人显示名")).to_be_disabled()
    expect(editor.get_by_role("button", name="保存", exact=True)).to_be_disabled()
    editor.get_by_role("button", name="重新读取").click()
    expect(editor.get_by_role("button", name="保存", exact=True)).to_be_enabled()
    expect(editor.get_by_label("个人显示名")).to_have_attribute("placeholder", TITLE)
    editor.get_by_role("button", name="取消").click()
    assert not wire and client.get(api + "/personal-metadata").json["revision"] == 0
