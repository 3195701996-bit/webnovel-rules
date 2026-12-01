"""#047 export through the private Flask API using synthetic, local editions."""
import json
from pathlib import PureWindowsPath

import pytest
from test_novel_annotations import NOTE, QUOTE, book, listed, put, select, write_catalog
from test_novel_annotations import (
    library as library,  # noqa: PLC0414 - reuse the isolated pytest fixture
)


def reference(mark):
    return {"id": mark["id"], "revision": mark["revision"]}


def export(c, api, *marks, **options):
    return c.post(api + "/export", json={"items": [reference(m) for m in marks], **options})


def test_export_order_literal_paragraphs_privacy_and_identical_quotes(library):
    c, root = library
    base, directory, first, second = book(root, url="https://library.invalid/read?token=origin-private")
    api = base + "/annotations"
    early = put(c, api, select(c, base, "Préface"))
    middle = put(c, api, select(c, base))
    later = put(c, api, select(c, base, "Fin."))
    twin = put(c, api, dict(select(c, base), note="另一条独立想法"))
    appendix = put(c, api, select(c, base, index=2))
    hidden = put(c, api, dict(select(c, base, "其他章节", index=2), note="未选的想法"))
    # Order and titles can change after creation. Chapter names need not be unique.
    write_catalog(directory, [dict(second, name="同名章"), dict(first, name="同名章")])
    path = directory / "_state.json"
    state = json.loads(path.read_text())
    title = '测绘 / Atlas: 🌍?'
    state["book"].update(name=title, book_url="urn:edition:survey", auth_token="private-credential")
    path.write_text(json.dumps(state, ensure_ascii=False))
    (directory / "_progress.json").write_text('{"label":"private-progress"}')
    candidates = listed(c, api)
    request_order = [later, twin, early, middle, appendix, middle]
    expected = [appendix, early, *sorted((middle, twin), key=lambda m: m["id"]), later]
    for options in ({}, {"include_notes": False}, {"include_notes": True}):
        response = export(c, api, *request_order, **options)
        assert response.status_code == 200 and response.cache_control.no_store
        result = response.json
        assert result.keys() == {"ok", "title", "filename", "markdown", "items"}
        assert result["ok"] and result["title"] == title
        assert result["filename"].endswith(".md") and "Atlas" in result["filename"]
        assert not set(result["filename"]) & set('/\\:*?"<>|')
        include = options.get("include_notes", False)
        assert result["items"] == [
            {"id": m["id"], "title": "同名章", "quote": m["quote"], "color": m["color"], "note": m["note"] if include else ""}
            for m in expected]
        md = result["markdown"]
        assert md.count("## 同名章") == 2 and md.count("> Déjà e\u0301 🙂\n>\n> Über 𠀀") == 3
        assert md.index("Über 𠀀") < md.index("Préface") < md.rindex("Über 𠀀") < md.index("Fin.")
        assert (NOTE.splitlines()[0] in md) == include and ("个人想法" in md) == include
        payload = json.dumps(result, ensure_ascii=False)
        for private in (str(directory), "urn:edition:survey", first["url"], "origin-private", "private-credential",
                        "private-progress", hidden["id"], hidden["note"], middle["revision"]):
            assert private not in payload
        if not include:
            assert NOTE.splitlines()[0] not in payload and twin["note"] not in payload
    assert listed(c, api) == candidates


def assert_rejected(response, status):
    assert response.status_code == status and response.cache_control.no_store
    assert response.json.keys() == {"ok", "error"} and response.json["ok"] is False
    assert response.json["error"]


def test_mixed_changed_deleted_unknown_or_other_edition_rejects_entire_export(library):
    c, root = library
    base, directory, ch, other = book(root)
    sibling, _, _, _ = book(root, key="other")
    api = base + "/annotations"
    valid = put(c, api, select(c, base))
    stale = put(c, api, select(c, base, "Fin."))
    changed = put(c, api + "/" + stale["id"], {"revision": stale["revision"], "color": "rose", "note": "updated"})
    deleted = put(c, api, select(c, base, "Préface"))
    assert c.delete(api + "/" + deleted["id"], query_string={"revision": deleted["revision"]}).json == {"ok": True}
    foreign = put(c, sibling + "/annotations", select(c, sibling))
    for invalid in (stale, deleted, foreign, dict(valid, id="not-a-stored-id"), dict(valid, revision="wrong")):
        assert_rejected(export(c, api, valid, invalid, include_notes=True), 409)
        assert_rejected(export(c, api, invalid, valid), 409)
    fresh = export(c, api, changed, include_notes=True)
    assert fresh.json["items"] == [{"id": changed["id"], "title": ch["name"], "quote": "Fin.",
                                    "color": "rose", "note": "updated"}]
    assert_rejected(export(c, api, changed, stale), 409)
    assert_rejected(c.post(api + "/export", json={"items": [reference(valid), {"id": stale["id"]}]}), 400)
    write_catalog(directory, [ch, other], source="replacement")
    assert_rejected(export(c, api, valid), 409)
    write_catalog(directory, [ch, other])
    assert export(c, api, valid).json["items"][0]["quote"] == QUOTE


def test_export_snapshot_without_cache_and_unorderable_chapters(library):
    c, root = library
    base, directory, ch, other = book(root)
    api = base + "/annotations"
    one = put(c, api, select(c, base))
    two = put(c, api, select(c, base, "其他章节", index=2))
    for cache in directory.glob("*.cache"):
        cache.unlink()
    assert export(c, api, one, two).json["items"][0]["quote"] == QUOTE
    for chapters in ([other], [other, ch, ch]):
        write_catalog(directory, chapters)
        assert_rejected(export(c, api, two, one), 409)


@pytest.mark.parametrize("body", [
    {}, {"items": []}, {"items": "all"}, {"items": [None]}, {"items": [{"id": "x"}]},
] + [{"items": [{"id": "x", "revision": "r"}], "include_notes": value} for value in (None, "false", 0, 1)])
def test_invalid_selection(library, body):
    c, root = library
    base, directory, _, _ = book(root)
    assert_rejected(c.post(base + "/annotations/export", json=body), 400)
    assert not (directory / "_annotations.sqlite3").exists()


def test_literal_markdown_and_portable_filename(library):
    c, root = library
    quote = "# À lire\n[plan](ailleurs) & *atlas* 🙂"
    url = "https://source.invalid/chapitre"
    base, directory, _, _ = book(root, url=url, lines=quote.splitlines())
    api = base + "/annotations"
    mark = put(c, api, select(c, base, quote))
    path = directory / "_state.json"
    state = json.loads(path.read_text())
    state["chapters"][0]["name"] = url
    for name in ("CON.txt", '👍' * 200, str(directory / "original.txt"), state["book"]["book_url"]):
        state["book"]["name"] = name
        path.write_text(json.dumps(state))
        response = export(c, api, mark)
        assert response.status_code == 200
        result = response.json
        filename = result["filename"]
        assert PureWindowsPath(filename).name == filename and filename.endswith(".md")
        assert not PureWindowsPath(filename).is_reserved() and len(filename.encode("utf-8")) <= 255
        assert result["title"] == ("未命名作品" if name in (str(directory / "original.txt"), "urn:edition:survey") else name)
        assert result["items"][0]["quote"] == quote and result["items"][0]["title"] == "第1章"
        assert url not in json.dumps(result, ensure_ascii=False)
        assert "> \\# À lire\n>\n> \\[plan\\](ailleurs) &amp; \\*atlas\\* 🙂" in result["markdown"]


def test_single_card_and_markdown_keep_full_length_selected_text(library):
    c, root = library
    paragraphs = ["🌊" * 2047, "é" * 2047 + "𠀀"]
    quote = "\n".join(paragraphs)
    note = "📝" * 1999 + "終"
    base, _, _, _ = book(root, lines=paragraphs)
    api = base + "/annotations"
    mark = put(c, api, dict(select(c, base, quote), note=note))
    response = export(c, api, mark, include_notes=True)
    assert response.status_code == 200
    item, = response.json["items"]
    assert item["quote"] == quote and len(item["quote"]) == 4096 and item["note"] == note
    assert response.json["markdown"].split("\n\n")[-3:] == [
        "> " + paragraphs[0] + "\n>\n> " + paragraphs[1], "**个人想法**", "> " + note + "\n"]
