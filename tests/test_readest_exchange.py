import copy
import hashlib
from pathlib import Path

import pytest

from engine import novel_annotations as marks

ASSET = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/exchange155/estuary.epub"
PRIVATE = "Private payroll observation"
QUOTES = ["brass gauge beside the pier.\nTwo surveyors signed", "blue line on the piling.\nThe relief crew repeated"]


def book(client, raw=None):
    raw = raw or ASSET.read_bytes()
    response = client.post("/api/books/import?filename=estuary.epub", data=raw)
    assert response.status_code in (200, 201), response.get_data(as_text=True)
    return response.json["key"]


def seed(client, key):
    import json

    from server import novel_api
    d = Path(novel_api.BOOKS_DIR) / key
    state = json.loads((d / "_state.json").read_text())
    rows = []
    for chapter, quote, color in zip(state["chapters"], QUOTES, ("yellow", "blue")):
        ch, text = marks._paragraphs(d, state["chapters"], chapter["url"])
        a, b = next(text.occurrences(quote))
        reply = client.post(f"/api/books/{key}/annotations", json={
            "url": ch["url"], "chapter_revision": ch["revision"], "start": a, "end": b,
            "quote": quote, "note": PRIVATE, "color": color})
        assert reply.status_code in (200, 201), reply.json
        rows.append(reply.json["item"])
    return rows


def take(client, key, rows, thoughts=False):
    r = client.post(f"/api/books/{key}/annotations/readest/export", json={
        "items": [{k: row[k] for k in ("id", "revision")} for row in rows], "include_notes": thoughts})
    assert r.status_code == 200, r.json
    return r.json["file"]


def send(client, key, file, confirm=""):
    r = client.post(f"/api/books/{key}/annotations/readest/import", json={"file": file, "confirm": confirm})
    assert r.status_code == 200, r.json
    return r.json


@pytest.fixture
def api(monkeypatch, tmp_path):
    from app import app
    from server import novel_api
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "books"))
    return app.test_client()


def test_exchange_round_trip_and_conflicts(api, tmp_path):
    import json
    key = book(api)
    rows = seed(api, key)
    file = take(api, key, rows)
    assert PRIVATE not in json.dumps(file) and key not in json.dumps(file)
    assert [r["note"] for r in take(api, key, rows, True)["annotations"]] == [PRIVATE] * 2
    assert [r["status"] for r in send(api, key, file)["rows"]] == ["duplicate"] * 2
    for row in rows:
        assert api.delete(f"/api/books/{key}/annotations/{row['id']}?revision={row['revision']}").status_code == 200
    file["annotations"][0]["cfi"] = "epubcfi(/6/990!/4/32/1:20)"
    preview = send(api, key, file)
    assert [r["message"] for r in preview["rows"]] == ["已按引文重新定位", "原位置已核对"]
    assert send(api, key, file, preview["token"])["imported"] == 2
    assert [r["status"] for r in send(api, key, file)["rows"]] == ["duplicate"] * 2
    again = api.get(f"/api/books/{key}/annotations").json["items"]
    for new, old in zip(again, rows):
        loc = api.post(f"/api/books/{key}/annotations/{new['id']}/resolve", json={}).json["location"]
        assert (loc["start"], loc["end"], loc["quote"]) == (old["start"], old["end"], old["quote"])
        assert new["note"] == ""
    assert hashlib.sha256((tmp_path / "books" / key / "original.epub").read_bytes()).digest() == hashlib.sha256(ASSET.read_bytes()).digest()
    bad = copy.deepcopy(file)
    item = bad["annotations"][0]
    item.update(id="external", text="Sound the bell twice.")
    bad["annotations"][1]["unsupportedField"] = 3
    check = send(api, key, bad)
    assert [r["status"] for r in check["rows"]] == ["skipped"] * 2
    assert "多处" in check["rows"][0]["message"] and "unsupportedField" in check["rows"][1]["message"]
    twin = book(api, ASSET.read_bytes() + b"other edition")
    assert all("版本" in r["message"] for r in send(api, twin, file)["rows"])


def test_chrome_file_roundtrip_from_shelf(reader_browser, api, tmp_path):
    import json
    import os

    from playwright.sync_api import expect
    base, page = reader_browser
    page.goto(base + "/library?tab=downloaded")
    with page.expect_file_chooser() as choose:
        page.locator("label.shelf-import").filter(has=page.locator("#local-book-file")).click()
    choose.value.set_files(str(ASSET))
    page.get_by_role("link", name="打开作品").click()
    key = "local_" + hashlib.sha256(ASSET.read_bytes()).hexdigest()
    rows = seed(api, key)
    page.get_by_text("更多工具", exact=True).click()
    page.get_by_role("link", name="导出划线笔记").click()
    expect(page.locator("#readest-exchange")).to_be_visible()
    page.get_by_role("button", name="全选本书").click()
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="导出所选划线 JSON").click()
    saved = tmp_path / "exchange.json"
    downloaded.value.save_as(saved)
    file = json.loads(saved.read_bytes())
    assert len(file["annotations"]) == 2 and PRIVATE not in saved.read_text()
    if out := os.environ.get("WR_EXCHANGE_EVIDENCE"):
        (Path(out) / "web-export.json").write_bytes(saved.read_bytes())
    returned = ASSET.with_name("readest-return.json")
    assert returned.is_file()
    page.locator("#readest-file").set_input_files(str(returned))
    expect(page.locator("#readest-rows li").filter(has_text="已有相同划线")).to_have_count(2)
    expect(page.locator("#readest-confirm")).to_be_hidden()
    for row in rows:
        api.delete(f"/api/books/{key}/annotations/{row['id']}?revision={row['revision']}")
    page.locator("#readest-file").set_input_files(str(returned))
    page.get_by_role("button", name="确认导入已定位划线").click()
    expect(page.locator("#readest-message")).to_contain_text("已导入 2 条")
    marks_now = api.get(f"/api/books/{key}/annotations").json["items"]
    page.get_by_role("link", name="返回作品").click()
    page.locator("#read-btn").click()
    expect(page.locator("#paper h1")).to_be_visible()
    for row in marks_now:
        page.keyboard.press("Alt+Shift+n")
        panel = page.locator("#novel-annotations")
        panel.get_by_label("查看范围").select_option("book")
        panel.locator("li").filter(has_text=row["title"]).get_by_role("button", name="回到原文").click()
        expect(panel).to_be_hidden()
        expect(page.locator("#paper h1")).to_have_text(row["title"])
        page.wait_for_function(r"""({color, quote}) => {
            const group = CSS.highlights.get('novel-note-' + color);
            return group && [...group].map(r => r.toString()).join('').replace(/\s/g,'') === quote.replace(/\s/g,'');
        }""", arg={"color": row["color"], "quote": row["quote"]})
    if out := os.environ.get("WR_EXCHANGE_EVIDENCE"):
        page.screenshot(path=str(Path(out) / "chrome-highlight.png"))



def test_external_files_preserve_ranges_and_exported_identity():
    import json
    evidence = ASSET.parents[5] / "verification/155-readest"
    for client, returned in (("web", "readest-return.json"), ("android", "android-readest-return.json")):
        outgoing = json.loads((evidence / (client + "-export.json")).read_bytes())
        incoming = json.loads(ASSET.with_name(returned).read_bytes())
        assert outgoing["book"]["hash"] == incoming["book"]["hash"]
        assert "metaHash" in incoming["book"] and "location" in incoming and "progress" in incoming
        assert len(incoming["annotations"]) == len(outgoing["annotations"]) == 2
        for sent, received in zip(outgoing["annotations"], incoming["annotations"]):
            for field in ("id", "cfi", "color", "text", "style", "type", "createdAt", "note"):
                assert sent[field] == received[field]
            assert sent["note"] == ""


def test_verified_context_distinguishes_repeated_quote_and_requires_fresh_confirmation(api, tmp_path):
    import json
    key = book(api)
    directory = tmp_path / "books" / key
    state = json.loads((directory / "_state.json").read_bytes())
    chapter, native = marks._paragraphs(directory, state["chapters"], state["chapters"][0]["url"])
    quote = "Sound the bell twice."
    first, second = native.occurrences(quote)
    item = api.post(f"/api/books/{key}/annotations", json={
        "url": chapter["url"], "chapter_revision": chapter["revision"], "start": second[0], "end": second[1],
        "quote": quote, "color": "green", "note": PRIVATE}).json["item"]
    document = take(api, key, [item], True)
    assert api.delete(f"/api/books/{key}/annotations/{item['id']}?revision={item['revision']}").status_code == 200
    entry = document["annotations"][0]
    entry["cfi"] = entry["cfi"].replace("/12,", "/8,")  # points to the other identical sentence
    preview = send(api, key, document)
    assert preview["rows"][0]["message"] == "已按引文重新定位"
    assert any("个人想法" in w for w in preview["warnings"])
    assert send(api, key, document, preview["token"])["imported"] == 1
    saved = api.get(f"/api/books/{key}/annotations").json["items"][0]
    assert saved["start"] == second[0] and saved["start"] != first[0] and saved["note"] == PRIVATE
    assert api.post(f"/api/books/{key}/annotations/readest/import",
                    json={"file": document, "confirm": preview["token"]}).status_code == 409
    entry.update(id="independent-readest-id", cfi=entry["cfi"].replace("/8,", "/8[missing],"))
    assert "多处" in send(api, key, document)["rows"][0]["message"]
    entry["cfi"] = take(api, key, [saved])["annotations"][0]["cfi"].replace("/6/2!", "/6/2[a]!")
    entry["note"] = "different"
    assert "冲突" in send(api, key, document)["rows"][0]["message"]
    entry["note"] = ""
    assert send(api, key, document)["rows"][0]["status"] == "duplicate"
    assert api.get(f"/api/books/{key}/annotations").json["items"] == [saved]
