import csv
import io
import json

from playwright.sync_api import expect

from engine import vocabulary
from test_book_transfer import libraries as libraries
from test_novel_annotations import book, select


def seed(client, root):
    books = root / "books"
    books.mkdir()
    rows = []
    for key, lines in [
        ("harbour-a", ["“潮汐”退了。", '沿岸\t记录「风向」，原文有 "引号"。', "未选原句。"]),
        ("harbour-b", ["测绘员说，潮汐涨了！"]),
    ]:
        api, *_ = book(books, key, lines=lines)
        for word in (["潮汐", "风向", "未选"] if key.endswith("a") else ["潮汐"]):
            pick = select(client, api, word)
            body = dict(url=pick["url"], revision=pick["chapter_revision"], paragraph=pick["start"]["paragraph"],
                        start=pick["start"]["offset"], quote=word)
            reply = client.post(api + "/vocabulary", json=body)
            assert reply.status_code == 201, reply.json
            rows.append(reply.json["card"])
    return rows


def test_selection_contract_and_progress(libraries):
    client, use = libraries
    root = use("anki-contract")
    cards = seed(client, root)
    prefix = "/api/vocabulary/anki/"
    editions = client.get(prefix + "editions").json["items"]
    assert {item["edition"] for item in editions} == {card["edition"] for card in cards}
    assert len({item["title"] for item in editions}) == 1
    first = cards[0]["edition"]
    choices = client.get(prefix + "choices", query_string={"edition": first, "page": 1}).json["items"]
    assert {c["id"] for c in choices} == {c["id"] for c in cards if c["edition"] == first}
    assert client.get(prefix + "choices", query_string={"edition": first, "page": 0}).status_code == 400
    ids = [c["id"] for c in cards if c["word"] != "未选"]
    for invalid in [[], "one", [ids[0], ids[0]], ["bad"]]:
        assert client.post(prefix + "export", json={"ids": invalid}).status_code == 400
    assert client.post(prefix + "export", json={"ids": [ids[0], "f" * 64]}).status_code == 409
    before = [vocabulary.get(root, i) for i in ids]
    result = client.post(prefix + "export", json={"ids": ids})
    assert result.status_code == 200 and result.cache_control.no_store
    assert result.data == client.post(prefix + "export", json={"ids": ids[::-1]}).data
    records = list(csv.reader(io.StringIO(result.data.decode().split('\n', 4)[4]), delimiter='\t'))
    assert len(records) == 3
    assert {r[0] for r in records} == {"wr-vocab-" + i for i in ids}
    assert {r[2] for r in records} == {'沿岸\t记录「风向」，原文有 "引号"。', '“潮汐”退了。', '测绘员说，潮汐涨了！'}
    assert [vocabulary.get(root, i) for i in ids] == before


def test_web_select_across_editions_download_real_text(reader_browser, libraries, tmp_path):
    base, page = reader_browser
    client, use = libraries
    root = use("anki-browser")
    cards = seed(client, root)
    a, b = cards[0]["edition"], cards[-1]["edition"]
    progress = root / "book_progress.json"
    progress.write_text('{"harbour-a":{"idx":1,"pct":63}}')
    prior = progress.read_bytes()
    vocabulary.grade(root, cards[0]["id"], "remembered", 1)
    snapshot = vocabulary.listing(root)["items"]
    page.goto(base + '/vocabulary?book=harbour-a')
    page.get_by_role('link', name='选词导入 Anki').click()
    expect(page.get_by_label('作品版本')).to_have_value(a)
    page.get_by_text('首次导入设置').click()
    with page.expect_download() as model_event:
        page.get_by_role('link', name='保存笔记类型').click()
    model_event.value.save_as(tmp_path / 'reader-notetype.anki-json')
    model = json.loads((tmp_path / 'reader-notetype.anki-json').read_text())
    assert model['notes'] == [] and model['notetypes'][0]['fields'] == ['身份', '词', '原句', '出处']
    page.get_by_text('首次导入设置').click()
    for c in cards[:2]:
        page.locator(f'input[value="{c["id"]}"]').check()
    page.get_by_label('作品版本').select_option(b)
    page.locator('input[type=checkbox]').check()
    page.get_by_label('作品版本').select_option(a)
    expect(page.locator('input:checked')).to_have_count(2)
    expect(page.locator('#count')).to_have_text('已选 3 条')
    page.screenshot(path=tmp_path / "web-select.png")
    with page.expect_download() as event:
        page.get_by_role('button', name='保存 Anki 文本').click()
    assert event.value.suggested_filename == "reader-vocabulary.txt"
    event.value.save_as(tmp_path / "web.txt")
    assert (tmp_path / "web.txt").read_bytes() == client.post("/api/vocabulary/anki/export", json={
        "ids": [c["id"] for c in cards if c["word"] != "未选"]}).data
    assert progress.read_bytes() == prior
    assert vocabulary.listing(root)["items"] == snapshot
    (tmp_path / "expected.json").write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")


def test_anki_native_import_preserves_review_after_reopen(libraries, tmp_path):
    """Optional interoperability test using Anki's own importer and scheduler."""
    import pytest
    from html import unescape
    collection = pytest.importorskip("anki.collection")
    from anki.import_export_pb2 import ImportCsvRequest
    from engine import vocabulary_anki

    client, use = libraries
    cards = seed(client, use("anki-native"))
    expected = {"wr-vocab-" + c["id"]: c for c in cards if c["word"] != "未选"}
    filename = tmp_path / "cards.txt"
    filename.write_bytes(client.post("/api/vocabulary/anki/export", json={
        "ids": [c["id"] for c in expected.values()]}).data)
    model = tmp_path / "reader-notetype.anki-json"
    model.write_text(vocabulary_anki.note_type_text(), encoding="utf-8")
    path = str(tmp_path / "collection.anki2")

    def import_cards(col):
        meta = col.get_csv_metadata(str(filename), None)
        assert list(meta.global_notetype.field_columns) == [1, 2, 3, 4]
        return col.import_csv(ImportCsvRequest(path=str(filename), metadata=meta)).log

    def schedules(col):
        return (col.db.all("select id,nid,did,type,queue,due,ivl,reps,lapses from cards order by id"),
                col.db.all("select * from revlog order by id"))

    col = collection.Collection(path)
    try:
        col.import_json_file(str(model))
        assert not col.find_notes("")
        assert len(import_cards(col).new) == 3
        for nid in col.find_notes(""):
            note = col.get_note(nid)
            source = expected[note["身份"]]
            assert [unescape(note[k]) for k in ("词", "原句")] == [source["word"], source["sentence"]]
            assert source["edition"][:12] in note["出处"]
            card, = note.cards()
            card.start_timer()
            col.sched.answerCard(card, 4)
        before = schedules(col)
        assert len(before[1]) == 3 and all(c[6] > 0 for c in before[0])
    finally:
        col.close()
    col = collection.Collection(path)
    try:
        assert not import_cards(col).new
        assert len(col.find_notes("")) == len(col.find_cards("")) == 3
        assert schedules(col) == before
    finally:
        col.close()
