"""Exercise #072 through imported novels, cached source catalogs and Chrome downloads."""

import json
from io import BytesIO
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from test_epub_import import PNG, illustrated_epub
from test_short_chapters_web import write_book

from engine.app_utils import cache_key_of


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, state

    books = tmp_path / "books"
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
    return app.test_client(), books


def import_book(client, raw, extension):
    result = client.post("/api/books/import?filename=harbor." + extension, data=raw)
    assert result.status_code in (200, 201), result.json
    return result.json["key"]


def choose(client, key, *, formats=("epub", "txt"), positions=None, **options):
    endpoint = "/api/books/" + key + "/volume-export"
    plan = client.get(endpoint).json
    ids = [row["id"] for row in plan["volumes"]]
    body = {
        "catalog": plan["catalog"],
        "formats": list(formats),
        "volumes": ids if positions is None else [ids[i] for i in positions],
        **options,
    }
    response = client.post(endpoint + "/preview", json=body)
    assert response.status_code == 200, response.json
    return (
        endpoint,
        plan["volumes"],
        response.json,
        {**body, "revision": response.json["revision"]},
    )


def package_files(client, endpoint, body):
    saved = client.post(endpoint, json=body)
    assert saved.status_code == 200, saved.json
    assert saved.content_length == len(saved.data)
    assert saved.headers["X-Export-Revision"] == body["revision"]
    with ZipFile(BytesIO(saved.data)) as archive:
        assert archive.testzip() is None
        return {name: archive.read(name) for name in archive.namelist()}


def test_flat_single_and_multivolume_txt(shelf):
    client, books = shelf
    for text, labels in [
        ("第一章 同名\n雾。\n第一章 同名\n雨。", ["全书（目录未分卷）"]),
        ("第1卷 临海\n第一章 同名\n雾。\n第一章 同名\n雨。", ["第1卷 临海"]),
        (
            "序章\n旧港。\n第1卷 临海\n第一章 同名\n雾。\n第一章 同名\n雨。\n第二卷 内港\n第一章 同名\n潮。",
            ["未分卷章节", "第1卷 临海", "第二卷 内港"],
        ),
    ]:
        key = import_book(client, text.encode(), "txt")
        base, scopes, report, body = choose(client, key)
        assert [s["label"] for s in scopes] == labels
        assert report["ready"] and len(report["files"]) == len(scopes) * 2
        files = package_files(client, base, body)
        assert set(files) == {f["name"] for f in report["files"]}
        assert (books / key / "original.txt").read_bytes() == text.encode()
        for f in report["files"]:
            data = files[f["name"]]
            if f["format"] == "txt":
                assert not data.replace(b"\r\n", b"").count(b"\n")
                if f["label"] in ("第1卷 临海", "全书（目录未分卷）"):
                    assert (
                        data.decode().count("同名") == 2
                        and "雨。" in data.decode()
                        and "潮。" not in data.decode()
                    )
            else:
                with ZipFile(BytesIO(data)) as epub:
                    opf = ET.fromstring(epub.read("EPUB/package.opf"))
                    assert len(opf.find("{*}spine")) == f["exported_count"]
                assert (
                    client.post(
                        base.replace("/volume-export", "/epub/update/preview"),
                        data=data,
                    ).status_code
                    == 409
                )


@pytest.mark.parametrize("ncx", [False, True])
def test_nested_epub_and_preupgrade_catalog_round_trip(shelf, ncx, tmp_path):
    client, books = shelf
    if ncx:
        toc = (
            "<ncx><navMap>"
            + "".join(
                f'<navPoint><navLabel><text>第{n}卷</text></navLabel><content src="{refs[0]}"/>'
                + "".join(
                    f'<navPoint><navLabel><text>同名</text></navLabel><content src="{r}"/></navPoint>'
                    for r in refs
                )
                + "</navPoint>"
                for n, refs in [(1, ["t.xhtml#one", "t.xhtml#two"]), (2, ["end.xhtml"])]
            )
            + "</navMap></ncx>"
        )
    else:
        toc = (
            '<html xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol>'
            + "".join(
                f"<li><span>第{n}卷</span><ol>"
                + "".join(f'<li><a href="{r}">同名</a></li>' for r in refs)
                + "</ol></li>"
                for n, refs in [(1, ["t.xhtml#one", "t.xhtml#two"]), (2, ["end.xhtml"])]
            )
            + "</ol></nav></body></html>"
        )
    key = import_book(
        client, illustrated_epub(ncx=ncx, extra={"Book/toc": toc}, cover=PNG), "epub"
    )
    base, scopes, report, body = choose(client, key, vertical=True)
    assert [(s["label"], len(s["chapters"])) for s in scopes] == [
        ("第1卷", 2),
        ("第2卷", 1),
    ]
    files = package_files(client, base, body)
    for i, f in enumerate(report["files"]):
        data = files[f["name"]]
        if f["format"] == "epub":
            (tmp_path / f"{i}.epub").write_bytes(data)
            with ZipFile(BytesIO(data)) as epub:
                opf = ET.fromstring(epub.read("EPUB/package.opf"))
                spine = opf.find("{*}spine")
                assert (
                    spine.get("page-progression-direction") == "rtl"
                    and len(spine) == f["exported_count"]
                )
                assert "EPUB/vertical.css" in epub.namelist()
                assert any(
                    epub.read(n) == PNG
                    for n in epub.namelist()
                    if n.startswith("EPUB/assets/")
                )
        imported = import_book(client, data, f["format"])
        detail = client.get("/api/books/" + imported).json
        assert detail["done"] == f["exported_count"]
        contents = [
            client.get(f"/api/books/{imported}/chapter/{j}").json["content"]
            for j in range(1, detail["done"] + 1)
        ]
        assert ("图前文字。" in "".join(contents)) == (f["label"] == "第1卷")
    state_path = books / key / "_state.json"
    snapshot = json.loads(state_path.read_text())
    snapshot["book"].pop("epub_volume_catalog")
    for ch in snapshot["chapters"]:
        ch.pop("volume")
        ch.pop("volume_id")
    state_path.write_text(json.dumps(snapshot))
    assert client.get(base).json["volumes"] == scopes
    assert client.get(base).json["catalog"] == body["catalog"]


def test_mixed_txt_volume_headers_share_the_existing_reader_catalog(shelf):
    client, _ = shelf
    raw = "第一卷 海港\n第一章\n春潮。\n第二卷 第一章 山港\n秋潮。\n第二章\n冬潮。"
    key = import_book(client, raw.encode(), "txt")
    _, scopes, _, _ = choose(client, key)
    assert [(s["label"], len(s["chapters"])) for s in scopes] == [("第一卷 海港", 1), ("第二卷", 2)]


def test_adapter_volume_records():
    from engine.adapters.ixdzs import Adapter
    from engine.novel_volumes import volume_catalog

    items = [
        {"ctype": t, "title": name, "ordernum": n}
        for n, (t, name) in enumerate(
            [("1", "北港"), ("0", "相遇"), ("0", "归来"), ("1", "北港"), ("0", "相遇")],
            1,
        )
    ]
    adapter = SimpleNamespace(
        base="https://catalog.invalid",
        _post=lambda *a, **kw: json.dumps({"data": items}),
    )
    rows = Adapter.get_toc(
        adapter, SimpleNamespace(book_url="https://catalog.invalid/read/82/")
    )
    scopes, _ = volume_catalog("book", {"chapters": rows})
    assert [(s.label, len(s.chapters)) for s in scopes] == [("北港", 2), ("北港", 1)]
    assert scopes[0].key != scopes[1].key


@pytest.fixture
def field_book(shelf):
    client, books = shelf
    path = write_book(
        books,
        "survey",
        "港湾调查",
        [
            ("第一卷第一章 初见", "潮水初涨。\n小书亭app"),
            ("推书《测试作品》", "《测试作品》\n求帮忙追读！"),
            ("待补", None),
            ("第二卷第一章 初见", "第二片海域。\n〔插图 12〕"),
            ("第三卷 第一章 缺失", None),
        ],
    )
    return client, path


def test_scoped_txt_matches_reader_options_and_chapter_exceptions(field_book):
    from engine.cleaning_review import chapter_id

    client, state_path = field_book
    snapshot = json.loads(state_path.read_bytes())
    rows = snapshot["chapters"][:3]
    snapshot["chapters"] = rows
    state_path.write_text(json.dumps(snapshot))
    exceptions = state_path.parent.parent.parent / "novel_cleaning_exceptions.json"
    for clean, omit, keep in [(False, False, False), (True, True, False), (True, True, True)]:
        exceptions.write_text(json.dumps({"survey": [chapter_id(r) for r in rows[:2]] if keep else []}))
        base, _, report, body = choose(client, "survey", formats=["txt"], clean=clean, omit_promotions=omit)
        data, = package_files(client, base, body).values()
        endpoint = "/api/books/survey/txt"
        query = {"clean": int(clean), "omit_promotions": int(omit)}
        whole = client.get(endpoint + "/preview", query_string=query).json
        ordinary = client.get(endpoint, query_string={**query, "layout": "reader", "revision": whole["revision"]})
        assert data == ordinary.data
        assert report["files"][0]["kept_count"] == (2 if keep else 0)
        assert ("小书亭app" in data.decode()) == (not clean or keep)
        assert ("推书" in data.decode()) == (not omit or keep)


def test_partial_empty_and_conflicts(field_book, monkeypatch):
    from server import novel_volume_export

    client, path = field_book
    base, scopes, empty, empty_body = choose(client, "survey", positions=[2])
    assert not empty["ready"] and [
        m["source_index"] for m in empty["files"][0]["missing"]
    ] == [5]
    assert client.post(base, json=empty_body).status_code == 409
    _, _, report, body = choose(
        client,
        "survey",
        positions=[0, 1],
        clean=True,
        omit_promotions=True,
        vertical=True,
    )
    assert report["ready"]
    first = report["files"][0]
    assert (
        first["missing"][0]["source_index"] == 3
        and first["omitted"][0]["source_index"] == 2
    )
    files = package_files(client, base, body)
    text = files[
        next(
            f["name"]
            for f in report["files"]
            if f["volume"] == scopes[0]["id"] and f["format"] == "txt"
        )
    ].decode()
    assert "小书亭app" not in text and "推书" not in text
    assert client.post(base, json={**body, "vertical": False}).status_code == 409
    assert (
        client.post(
            base + "/preview", json={**body, "volumes": body["volumes"] * 2}
        ).status_code
        == 400
    )

    snapshot = json.loads(path.read_bytes())
    target = path.parent / (cache_key_of(snapshot["chapters"][0]["url"]) + ".cache")
    before = target.read_bytes()
    original = novel_volume_export.build_reader_export

    def change_after_render(*args, **kwargs):
        result = original(*args, **kwargs)
        if not kwargs["preview"] and target.read_bytes() == before:
            target.write_bytes(before.replace("潮".encode(), "浪".encode()))
        return result

    monkeypatch.setattr(novel_volume_export, "build_reader_export", change_after_render)
    failed = client.post(base, json=body)
    assert failed.status_code == 409 and "Content-Disposition" not in failed.headers
    snapshot["book"]["source_uid"] = "replacement"
    path.write_text(json.dumps(snapshot))
    assert client.post(base + "/preview", json=body).status_code == 409
    assert client.get(base).json["volumes"][0]["id"] != scopes[0]["id"]


@pytest.mark.parametrize("width", [320, 1280])
def test_detail_download_keyboard_touch_and_stale(
    field_book, reader_browser, width, tmp_path
):
    expect = pytest.importorskip("playwright.sync_api").expect
    _, state_path = field_book
    origin, desktop = reader_browser
    if width == 320:
        page = desktop.context.browser.new_page(
            is_mobile=True, has_touch=True, viewport={"width": width, "height": 720}
        )
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(origin + "/")
                else route.abort()
            ),
        )
    else:
        page = desktop
        page.set_viewport_size({"width": width, "height": 800})
    page.goto(origin + "/novel_detail?key=survey")
    page.get_by_text("更多工具", exact=True).click()
    page.get_by_role("button", name="导出电子书").press("Enter")
    parent = page.get_by_role("dialog", name="导出电子书")
    parent.get_by_role("combobox").select_option("epub")
    parent.get_by_label("竖排阅读（从右向左翻页）").check()
    parent.get_by_label("排除明确推广独立页（仅影响本次导出）").check()
    trigger = parent.get_by_role("button", name="按卷与格式导出")
    trigger.press("Enter")
    dialog = page.get_by_role("dialog", name="按卷与格式导出")
    first = dialog.get_by_role("checkbox", name="第一卷 ·")
    if width == 320:
        first.tap()
    else:
        first.press("Space")
    dialog.get_by_role("checkbox", name="第二卷 ·").check()
    dialog.get_by_label("TXT 纯文本").check()
    dialog.get_by_text("阅读版选项", exact=True).click()
    expect(dialog.get_by_label("EPUB 竖排阅读")).to_be_checked()
    expect(dialog.get_by_label("排除明确推广独立页")).to_be_checked()
    dialog.get_by_text("阅读版选项", exact=True).click()
    preview = dialog.get_by_role("button", name="核对分卷预览")
    save = dialog.get_by_role("button", name="下载组合包（ZIP）")
    preview.click()
    expect(dialog.get_by_role("status")).to_contain_text("部分导出")
    dialog.get_by_text("第一卷 · EPUB、TXT · 1 章，缺 1，排除 1", exact=True).click()
    expect(
        dialog.locator("[data-report] details[open]").get_by_text(
            "缺正文 · 原目录第 3 项 · 待补", exact=True
        )
    ).to_be_visible()
    snapshot = json.loads(state_path.read_bytes())
    target = state_path.parent / (
        cache_key_of(snapshot["chapters"][0]["url"]) + ".cache"
    )
    target.write_bytes(target.read_bytes().replace("潮".encode(), "浪".encode()))
    save.click()
    expect(dialog.get_by_role("status")).to_contain_text("已变化")
    expect(save).to_be_disabled()
    preview.click()
    expect(dialog.get_by_role("status")).to_contain_text("4 个文件")
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
    page.screenshot(path=tmp_path / f"分卷-{width}.png")
    with page.expect_download() as saved:
        save.click()
    assert saved.value.failure() is None
    path = tmp_path / "港湾调查-分卷.zip"
    saved.value.save_as(path)
    with ZipFile(path) as package:
        assert len(package.namelist()) == 4 and package.testzip() is None
        (first_txt,) = [
            n for n in package.namelist() if n.endswith(".txt") and "第一卷" in n
        ]
        assert "浪水初涨。" in package.read(first_txt).decode()
        for name in package.namelist():
            if name.endswith(".epub"):
                (tmp_path / name).write_bytes(package.read(name))
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    expect(parent.get_by_role("combobox")).to_have_value("epub")
