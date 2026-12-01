"""Chapter-cache retention from the actual downloaded shelf, using only synthetic local works."""

import json
import os
from pathlib import Path

import pytest
from manga_detail_web_actions import open_manga_tools
from novel_detail_web_actions import open_novel_tools
from PIL import Image
from test_book_transfer import (
    libraries as libraries,  # noqa: PLC0414 - shared pytest fixture
)
from test_manga_read_lists import comic

from engine.app_utils import cache_key_of

expect = pytest.importorskip("playwright.sync_api").expect
NOVEL = {"kind": "novel", "key": "harbor-log"}
MANGA = {"kind": "manga", "source": "copymanga", "key": "harbor-log"}
TITLE = "河岸记录"
NAMES = [f"第{i}章 测站" for i in range(1, 8)]
API = "/api/storage/retention/"


@pytest.fixture
def shelf(libraries, reader_browser, monkeypatch):
    from server import novel_api, state, storage

    client, use = libraries
    root = use("retention")
    monkeypatch.setattr(state, "_manga_lib_stats", {})
    monkeypatch.setattr(
        state, "MANGA_LIBRARY_STATS_FILE", str(root / "manga_stats.json")
    )
    for name in (
        "DATA_DIR",
        "BOOKS_DIR",
        "BOOK_PROGRESS_FILE",
        "MANGA_DIR",
        "MANGA_CACHE_DIR",
        "MANGA_DOWNLOADS_DIR",
        "MANGA_LIBRARY_FILE",
        "MANGA_HISTORY_FILE",
    ):
        if hasattr(storage, name):
            monkeypatch.setattr(storage, name, getattr(state, name))
    folder = root / "books" / NOVEL["key"]
    folder.mkdir(parents=True)
    book_url = "https://survey.example.invalid/harbor"
    source = {
        "uid": "retention-survey",
        "enabled": True,
        "name": "测站书源",
        "url": book_url,
    }
    monkeypatch.setattr(
        novel_api, "get_by_uid", lambda uid: source if uid == source["uid"] else None
    )
    urls = [f"{book_url}/{i}" for i in range(len(NAMES))]
    rows = [{"name": name, "url": url} for name, url in zip(NAMES, urls)]
    (folder / "_state.json").write_text(
        json.dumps(
            {
                "book": {
                    "name": TITLE,
                    "book_url": book_url,
                    "source_uid": source["uid"],
                },
                "chapters": rows,
                "completed": urls,
            }
        )
    )
    novel_files = {
        name: folder / (cache_key_of(url) + ".cache") for name, url in zip(NAMES, urls)
    }
    for i, (name, path) in enumerate(novel_files.items(), 1):
        path.write_text("🧭航次记录" + "水位。" * i)
    base, page = reader_browser
    directory = root / "manga/downloads" / MANGA["source"] / MANGA["key"]
    directory.mkdir(parents=True)
    chapters = []
    manga_files = {}
    for i, name in enumerate(NAMES, 1):
        ident = f"c{i}"
        chapters.append(
            {
                "id": ident,
                "name": name,
                "download_page_count": 1,
                "local_archive": i == 2,
            }
        )
        dest = directory / ident / "0000.png"
        dest.parent.mkdir()
        Image.new("RGB", (24, 32), (27, i * 10, 63)).save(dest)
        manga_files[name] = dest
    (directory / "_info.json").write_text(
        json.dumps({"title": TITLE, "chapters": chapters})
    )
    (root / "manga/_library.json").write_text(
        json.dumps(
            [
                {
                    "source": MANGA["source"],
                    "comic_id": MANGA["key"],
                    "title": TITLE,
                    "status": "done",
                    "chapters": len(chapters),
                    "images": len(chapters),
                }
            ]
        )
    )
    # Record real reading positions, including a jump over the sixth chapter.
    for i in [0, 1, 2, 3, 4, 6]:
        api = f"/api/books/{NOVEL['key']}"
        ch = client.get(api + f"/chapter/{i + 1}").json
        end = 1 if i == 3 else len(ch["content"])
        assert (
            client.post(
                api + "/recap/passages",
                json={
                    "chapter_url": urls[i],
                    "revision": ch["revision"],
                    "passages": [{"paragraph": 0, "start": 0, "end": end}],
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                api + "/progress",
                json={
                    "idx": i + 1,
                    "name": NAMES[i],
                    "pct": 100,
                    "chapter_url": urls[i],
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/manga/history",
                json={
                    "source": MANGA["source"],
                    "comic_id": MANGA["key"],
                    "title": TITLE,
                    "idx": i,
                    "chapter_id": chapters[i]["id"],
                    "chapter_label": NAMES[i],
                    "pos": NAMES[i] + " P1",
                },
            ).status_code
            == 200
        )
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(6000)
    yield client, base, page, novel_files, manga_files
    assert not errors


def open_from_shelf(base, page, work):
    if work["kind"] == "manga":
        # Tests disable the shelf worker. Build its real on-disk counts before entering the shelf.
        from server import state

        source, key = work["source"], work["key"]
        state._manga_lib_stats[state._manga_stats_skey(source, key)] = (
            state._manga_stats_compute_entry(source, key)
        )
    page.goto(base + "/library?tab=downloaded")
    if work["kind"] == "novel":
        page.locator('button.detail-btn[data-key="' + work["key"] + '"]').click()
        open_novel_tools(page)
    else:
        page.locator('.manga-library-open[href*="id=' + work["key"] + '"]').click()
        open_manga_tools(page)
    panel = page.locator("#work-retention")
    with page.expect_response(lambda r: r.url.endswith(API + "preview")) as response:
        page.get_by_role("button", name="管理空间", exact=True).click()
    assert response.value.request.post_data_json == {"work": work}
    assert response.value.ok, response.value.text()
    expect(panel).to_be_visible()
    return panel


def save(panel, enabled, keep):
    panel.get_by_label("允许回收本作已读缓存").set_checked(enabled)
    if enabled:
        panel.get_by_label("保留最近章节数").fill(str(keep))
    panel.get_by_role("button", name="保存规则").click()


def checks(panel):
    return panel.locator("[data-chapters] input")


def confirm(panel):
    panel.get_by_role("button", name="核对所选章节").click()
    return panel.get_by_role("button", name="确认回收所选缓存")


def test_partial_response_and_failed_refresh_preserve_only_remaining_selection(
    shelf, monkeypatch
):
    client, base, page, files, _ = shelf
    page.set_viewport_size({"width": 320, "height": 730})
    panel = open_from_shelf(base, page, NOVEL)
    save(panel, True, 0)
    expect(panel.locator("[data-preview]")).to_be_visible()
    live = client.post(API + "preview", json={"work": NOVEL}).json
    first, retry = live["chapters"][0], live["chapters"][2]
    panel.get_by_role("button", name="全选", exact=True).press("Enter")
    expect(panel.locator("[data-chapters] input:checked")).to_have_count(
        len(live["chapters"])
    )
    panel.get_by_role("button", name="取消全选").click()
    expect(panel.locator("[data-review]")).to_be_disabled()
    for row in [first, retry]:
        panel.get_by_label(row["name"]).check()
    confirm(panel)
    expect(panel.locator("[data-confirm-list] li")).to_have_count(2)
    panel.get_by_role("button", name="返回选择").click()
    assert all(path.exists() for path in files.values())

    remove = os.remove

    def fail_one_file(path, *args, **kwargs):
        if Path(path) == files[retry["name"]]:
            raise PermissionError("synthetic temporary file is in use")
        return remove(path, *args, **kwargs)

    with monkeypatch.context() as failure:
        failure.setattr(os, "remove", fail_one_file)
        with page.expect_response(lambda r: r.url.endswith(API + "apply")) as partial:
            confirm(panel).press("Enter")
    assert partial.value.status == 500
    assert partial.value.request.post_data_json == {
        "work": NOVEL,
        "revision": live["revision"],
        "chapter_ids": [first["id"], retry["id"]],
    }
    assert partial.value.json()["removed"] == [first["id"]]
    assert not files[first["name"]].exists() and files[retry["name"]].exists()
    expect(panel.get_by_role("status").last).to_contain_text("请刷新")
    expect(panel.locator("[data-review]")).to_be_disabled()
    expect(panel.get_by_label(first["name"])).not_to_be_checked()
    expect(panel.get_by_label(retry["name"])).to_be_checked()

    page.route(
        "**" + API + "preview",
        lambda r: r.fulfill(status=503, json={"ok": False, "error": "暂时无法读取"}),
        times=1,
    )
    panel.get_by_role("button", name="刷新预览").click()
    expect(panel.get_by_role("status").last).to_contain_text("暂时无法读取")
    panel.get_by_role("button", name="刷新预览").click()
    expect(checks(panel)).to_have_count(len(live["chapters"]) - 1)
    expect(panel.get_by_label(retry["name"])).to_be_checked()
    expect(panel.locator("[data-chapters] input:checked")).to_have_count(1)
    assert panel.evaluate(
        "e => e.scrollWidth <= e.clientWidth && e.offsetWidth <= innerWidth"
    )
    with page.expect_response(lambda r: r.url.endswith(API + "apply")) as done:
        confirm(panel).click()
    assert done.value.ok and done.value.request.post_data_json["chapter_ids"] == [
        retry["id"]
    ]
    assert {name for name, path in files.items() if not path.exists()} == {
        first["name"],
        retry["name"],
    }


@pytest.mark.parametrize("work", [NOVEL, MANGA], ids=["novel", "manga"])
def test_real_subset_and_exclusion_from_downloaded_shelf(shelf, work):
    client, base, page, novel_files, manga_files = shelf
    files = novel_files if work == NOVEL else manga_files
    before = {name: path.read_bytes() for name, path in files.items()}
    page.set_viewport_size({"width": 375, "height": 810})
    panel = open_from_shelf(base, page, work)
    expect(panel.get_by_label("允许回收本作已读缓存")).not_to_be_checked()
    expect(panel.get_by_label("保留最近章节数")).to_have_value("3")
    writes = []
    page.on(
        "request",
        lambda r: (
            writes.append(r.post_data_json) if r.url.endswith(API + "policy") else None
        ),
    )
    panel.get_by_label("允许回收本作已读缓存").check()
    for invalid in ["-1", "1.5", "1001"]:
        panel.get_by_label("保留最近章节数").fill(invalid)
        panel.get_by_role("button", name="保存规则").click()
        assert not writes and not panel.locator("form").evaluate(
            "f => f.checkValidity()"
        )
    expected = {NAMES[i] for i in ((0, 1, 2, 4) if work == NOVEL else (0, 2, 3, 4))}
    save(panel, True, 3)
    expect(checks(panel)).to_have_count(len(expected) - 1)
    expect(panel.get_by_label(NAMES[4])).to_have_count(0)
    save(panel, True, 0)
    expect(checks(panel)).to_have_count(len(expected))
    live = client.post(API + "preview", json={"work": work}).json
    candidates = live["chapters"]
    assert {c["name"] for c in candidates} == expected, live
    assert live["candidate_bytes"] == sum(
        files[c["name"]].stat().st_size for c in candidates
    )
    expect(checks(panel)).to_have_count(len(candidates))
    for row in candidates:
        expect(panel.get_by_label(row["name"])).to_have_accessible_name(
            f"{row['name']} {files[row['name']].stat().st_size} 字节"
        )
    expect(panel.locator("[data-summary]")).to_contain_text(
        f"{live['candidate_bytes']:,} 字节"
    )
    if directory := os.environ.get("WR_RETENTION_SCREENSHOTS"):
        page.screenshot(path=str(Path(directory) / f"{work['kind']}-preview.png"))
    picked = candidates[0]
    panel.get_by_label(picked["name"], exact=False).check()
    apply_button = confirm(panel)
    expect(panel.locator("[data-confirm-list] li")).to_have_text(
        [f"{picked['name']} · {picked['bytes']} 字节"]
    )
    if directory:
        page.screenshot(path=str(Path(directory) / f"{work['kind']}-review.png"))
    with page.expect_response(lambda r: r.url.endswith(API + "apply")) as reply:
        apply_button.press("Enter")
    assert reply.value.ok and reply.value.request.post_data_json == {
        "work": work,
        "revision": live["revision"],
        "chapter_ids": [picked["id"]],
    }
    assert reply.value.json()["freed_bytes"] == len(before[picked["name"]])
    expect(panel.locator("[role=status]")).to_contain_text("实际释放")
    assert not files[picked["name"]].exists()
    assert all(
        path.read_bytes() == before[name]
        for name, path in files.items()
        if name != picked["name"]
    )
    save(panel, False, None)
    expect(panel.locator("[role=status]")).to_contain_text("已排除")
    result = client.post(API + "preview", json={"work": work}).json
    assert not result["policy"]["enabled"] and result["chapters"] == []
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    expect(page.locator("#work-retention-open")).to_be_focused()


def test_independent_clients_recheck_policy_and_confirmed_preview(shelf):
    _, base, first, files, _ = shelf
    second = first.context.browser.new_page(viewport={"width": 390, "height": 800})
    second.route(
        "**/*",
        lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
    )
    a = open_from_shelf(base, first, NOVEL)
    b = open_from_shelf(base, second, NOVEL)
    save(a, True, 1)
    expect(a.locator("[data-preview]")).to_be_visible()
    with second.expect_response(lambda r: r.url.endswith(API + "policy")) as conflict:
        save(b, True, 0)
    assert conflict.value.status == 409
    expect(b.locator("[role=status]")).to_contain_text("已变化")
    expect(b.get_by_role("button", name="保存规则")).to_be_disabled()
    b.get_by_role("button", name="刷新预览").click()
    expect(b.get_by_label("保留最近章节数")).to_have_value("1")
    checks(a).first.check()
    apply = confirm(a)
    save(b, True, 1000)
    expect(b.locator("[data-summary]")).to_contain_text("0 章可回收")
    with first.expect_response(lambda r: r.url.endswith(API + "apply")) as old:
        apply.click()
    assert old.value.status == 409
    assert all(p.exists() for p in files.values())
    expect(a.locator("[data-review]")).to_be_disabled()
    a.get_by_role("button", name="刷新预览").click()
    expect(a.get_by_label("保留最近章节数")).to_have_value("1000")
    expect(checks(a)).to_have_count(0)
    second.close()


def test_disappeared_source_protects_online_novel_and_suppresses_count(
    shelf, monkeypatch
):
    from server import novel_api

    _, base, page, files, _ = shelf
    panel = open_from_shelf(base, page, NOVEL)
    save(panel, True, 0)
    expect(checks(panel)).to_have_count(4)
    checks(panel).first.check()
    monkeypatch.setattr(novel_api, "get_by_uid", lambda uid: None)
    with page.expect_response(lambda r: r.url.endswith(API + "preview")) as refreshed:
        panel.get_by_role("button", name="刷新预览").click()
    result = refreshed.value.json()
    assert result["protected_reason"] and not result["chapters"]
    expect(panel.locator("[data-reason]")).to_have_text(result["protected_reason"])
    expect(panel.locator("[data-preview]")).to_be_hidden()
    expect(panel.locator("[data-summary]")).to_be_empty()
    expect(checks(panel)).to_have_count(0)
    assert all(path.exists() for path in files.values())


def test_legacy_online_url_without_source_keeps_local_copy(shelf):
    from server import state

    _, base, page, files, _ = shelf
    manifest = files[NAMES[0]].parent / "_state.json"
    snapshot = json.loads(manifest.read_text())
    del snapshot["book"]["source_uid"]
    manifest.write_text(json.dumps(snapshot))
    state.invalidate_book_state(str(manifest))

    panel = open_from_shelf(base, page, NOVEL)
    with page.expect_response(lambda r: r.url.endswith(API + "preview")) as preview:
        save(panel, True, 0)
    result = preview.value.json()
    assert result["policy"]["enabled"] and not result["chapters"]
    expect(panel.locator("[data-reason]")).to_be_visible()
    expect(panel.locator("[data-reason]")).to_have_text(result["protected_reason"])
    expect(panel.locator("[data-summary]")).to_be_empty()
    expect(panel.locator("[data-review]")).to_be_hidden()
    assert all(path.exists() for path in files.values())


@pytest.mark.parametrize("kind", ["novel", "manga"])
def test_originals_show_protection_from_their_own_shelf_card(shelf, kind):
    client, base, page, _, _ = shelf
    if kind == "novel":
        raw = "第一章 原件\n只保存在这里的正文。".encode()
        key = client.post("/api/books/import?filename=独立原件.txt", data=raw).json[
            "key"
        ]
        work = {"kind": kind, "key": key}
        original = f"/api/books/{key}/original"
    else:
        raw = comic({"Series": "独立原件", "Number": "1"}, "独立原件", (40, 70, 90))
        key = client.post("/api/manga/import?filename=独立原件.cbz", data=raw).json[
            "key"
        ]
        work = {"kind": kind, "source": "local_cbz", "key": key}
        original = f"/api/manga/local_cbz/{key}/original"
    panel = open_from_shelf(base, page, work)
    expect(panel.locator("[data-reason]")).not_to_be_empty()
    expect(panel.locator("[data-review]")).not_to_be_visible()
    expect(panel.locator("[data-apply]")).not_to_be_visible()
    response = client.get(original)
    expect(panel.get_by_label("允许回收本作已读缓存")).to_be_hidden()
    assert response.status_code == 200 and response.data == raw
    response.close()


def test_same_title_cloud_only_catalogs_have_no_local_cleanup_action(shelf):
    _, base, page, _, _ = shelf
    calls = []
    page.on("request", lambda r: calls.append(r.url) if API in r.url else None)
    page.route(
        "**/api/search-detail",
        lambda r: r.fulfill(
            json={
                "ok": True,
                "name": TITLE,
                "chapters": [{"name": "线上章节", "url": "https://example.invalid/ch"}],
            }
        ),
    )
    page.goto(
        base
        + "/novel_detail?source_uid=example&book_url=https%3A%2F%2Fexample.invalid%2Fbook&name=河岸记录"
    )
    open_novel_tools(page)
    expect(page.locator("#work-retention-open")).to_be_hidden()
    page.route(
        "**/api/manga/copymanga/hosted",
        lambda r: r.fulfill(
            json={
                "id": "hosted",
                "title": TITLE,
                "chapters": [{"name": "线上章节", "id": "remote-1"}],
                "downloaded": [],
            }
        ),
    )
    page.goto(base + "/manga_detail?source=copymanga&id=hosted")
    open_manga_tools(page)
    expect(page.locator("#work-retention-open")).to_be_hidden()
    assert not calls
