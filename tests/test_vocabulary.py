from concurrent.futures import ThreadPoolExecutor
from playwright.sync_api import expect

from engine import vocabulary
from engine.novel_locations import LocationError
from test_book_transfer import libraries as libraries
from test_novel_annotations import book, cache, select, write_catalog
from test_offline_dictionary_web import reader as reader, dictionary_libraries, select_word


def test_two_editions_review_reread_and_conflicts(libraries):
    client, use = libraries
    root = use("cards")
    books = root / "books"
    books.mkdir()
    phrase = "潮汐"
    line = "上次听见潮汐。𠮷今天记录潮汐。余下另议。"
    a, directory, chapter, extra = book(books, "alpha", lines=[line])
    b, *_ = book(books, "beta", lines=["别处的潮汐。"])
    progress = root / "book_progress.json"
    progress.write_text('{"alpha":{"index":2,"pct":73}}')
    raw = progress.read_bytes()
    pick = select(client, a, phrase, occurrence=1)
    anchor = dict(url=pick["url"], revision=pick["chapter_revision"], paragraph=0,
                  start=pick["start"]["offset"], quote=phrase)
    assert client.post(a + "/vocabulary", json=dict(anchor, start=2)).status_code == 409
    added = client.post(a + "/vocabulary", json=anchor)
    assert added.status_code == 201, added.json
    card = added.json["card"]
    assert card["sentence"] == "𠮷今天记录潮汐。" and card["word_offset"] == 5
    assert client.post(a + "/vocabulary", json=anchor).json["created"] is False
    assert client.post(b + "/vocabulary", json=anchor).status_code == 409
    assert client.get("/api/vocabulary?book=beta").json["total"] == 0
    assert client.get("/api/vocabulary?due=1").json["due"] == 1
    url = "/api/vocabulary/" + card["id"]
    assert client.get(url + "/original").json["anchor"]["start"] == line.rindex(phrase)
    now = card["due_at"]
    def review():
        try:
            return vocabulary.grade(root, card["id"], "forgot", 1, now=now)
        except LocationError as error:
            return error.status
    with ThreadPoolExecutor(2) as executor:
        first, second = executor.map(lambda _: review(), range(2))
    winner, = (v for v in (first, second) if isinstance(v, dict))
    assert 409 in (first, second)
    assert winner["due_at"] == now + 600
    assert vocabulary.listing(root, due_only=True, now=now + 599)["items"] == []
    assert vocabulary.listing(root, due_only=True, now=now + 600)["due"] == 1
    remembered = vocabulary.grade(root, card["id"], "remembered", 2, now=now + 600)
    assert remembered["due_at"] == now + 600 + 86400
    assert client.post(url + "/review", json=dict(result="forgot", version=2)).status_code == 409
    cache(directory, chapter["url"], "测绘记录\n新添前言。\n" + line)
    resolved = client.get(url + "/original").json
    assert resolved["anchor"]["paragraph"] == 1 and resolved["sentence"] == card["sentence"]
    cache(directory, chapter["url"], "测绘记录\n甲潮汐乙。\n丙潮汐丁。")
    assert client.get(url + "/original").status_code == 409
    write_catalog(directory, [chapter, extra], source="replacement")
    assert client.get(url + "/original").status_code == 409
    assert vocabulary.get(root, card["id"])["sentence"] == card["sentence"]
    assert client.post(url + "/remove", json={"version": 2}).status_code == 409
    assert client.post(url + "/remove", json={"version": 3}).status_code == 200
    assert client.get("/api/vocabulary").json["total"] == 0
    assert progress.read_bytes() == raw


def test_reader_to_vocabulary_and_shelf(reader):
    _, page = reader
    panel = select_word(page, "BANK")
    panel.get_by_role("button", name="收藏选词和原句").click()
    expect(panel.locator("[data-save-status]")).to_contain_text("已收藏")
    with page.expect_popup() as child:
        panel.get_by_role("link", name="打开生词本").click()
    review = child.value
    expect(review.get_by_role("heading", name="BANK")).to_be_visible()
    review.get_by_role("button", name="回看原句").click()
    expect(review.get_by_role("status").filter(has_text="第 1 段")).to_contain_text("BANK")
    review.get_by_role("button", name="忘了").click()
    expect(review.locator("#status")).to_contain_text("待复习 0 条，共 1 条")
    review.get_by_label("复习范围").select_option("0")
    review.get_by_role("button", name="记得").click()
    expect(review.locator("#status")).to_contain_text("下次复习")
    review.get_by_role("link", name="返回书架").click()
    review.get_by_role("link", name="生词本", exact=True).click()
    expect(review.get_by_role("heading", name="生词本")).to_be_visible()
    review.close()
    panel.get_by_role("button", name="关闭").click()
    page.wait_for_function("getSelection().toString() === 'BANK'")
