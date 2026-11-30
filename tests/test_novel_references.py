import base64
import json

import pytest

from engine import novel_locations as loc
from engine.app_utils import cache_key_of


@pytest.fixture
def survey_library(tmp_path, monkeypatch):
    import app
    from server import novel_api

    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    client = app.app.test_client()

    def save_book(key, entries):
        root = tmp_path / key
        root.mkdir(exist_ok=True)
        chapters = []
        for url, title, body in entries:
            chapters.append(dict(url=url, name=title, images={"图版": "survey.png"}))
            if body is not None:
                (root / (cache_key_of(url) + ".cache")).write_text(body, encoding="utf-8")
        (root / "_state.json").write_text(json.dumps(dict(book={"name": "水准测线"}, chapters=chapters)))
        novel_api.invalidate_book_state(str(root / "_state.json"))
        return f"/api/books/{key}"

    return client, save_book, tmp_path


def cite(client, root, chapter=1, paragraph=0, start=0):
    shown = client.get(f"{root}/chapter/{chapter}").json
    assert shown["downloaded"]
    response = client.post(root + "/references", json={"anchor": dict(
        url=shown["url"], revision=shown["revision"], paragraph=paragraph, start=start)})
    assert response.status_code == 200, response.json
    return response.json


def test_reference_is_portable_and_uses_source_text_not_display_order(survey_library):
    client, save, directory = survey_library
    a = ("https://survey.example/field?token=private", "水准基点", "水准基点\n\n图版\n𠀀🙂河口的水准点。")
    b = ("https://survey.example/prism", "棱镜", "棱镜常数。")
    root = save("field-manual", [a, b])
    copied = cite(client, root, paragraph=1, start=2)
    assert copied["quote"] == "河口的水准点。"
    ref = copied["reference"]
    assert ref.startswith("wnref:1:") and len(ref) < 1024
    packed = ref.removeprefix("wnref:1:").split(".")[0]
    decoded = base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4))
    assert b"private" not in decoded and b"survey.example" not in decoded and b"field-manual" not in decoded
    save("field-manual", [b, a])
    before = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
    result = client.post(root + "/references/resolve", json={"reference": ref}).json
    assert result["mode"] == "exact" and not result["next"]
    item, = result["items"]
    assert (item["url"], item["index"], item["paragraph"], item["start"], item["quote"]) == (a[0], 2, 1, 2, copied["quote"])
    assert {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()} == before


def test_other_edition_requires_consent_and_exposes_all_duplicate_contexts(survey_library, monkeypatch):
    client, save, _ = survey_library
    a = ("urn:manual:a", "仪器", "校正")
    old = save("first", [a])
    ref = cite(client, old)["reference"]
    new = save("second", [("urn:revised:a", "附录", "北岸\n校正\n水尺\n南岸\n校正\n观测"),
                          ("urn:revised:absent", "缺页", None),
                          ("urn:revised:b", "勘误", "校正数据")])
    def resolve(**opts):
        return client.post(new + "/references/resolve", json={"reference": ref, **opts})
    declined = resolve()
    assert declined.status_code == 409 and declined.json["code"] == "other_edition"
    assert declined.json["quote"] == "校正"
    assert resolve(confirm_other_edition="true").status_code == 400
    monkeypatch.setattr(loc, "PAGE_HITS", 1)
    monkeypatch.setattr(loc, "PAGE_CHAPTERS", 1)
    opts = dict(confirm_other_edition=True)
    hits, missing = [], 0
    for _ in range(5):
        page = resolve(**opts)
        assert page.status_code == 200 and page.json["mode"] == "matches"
        hits.extend(page.json["items"])
        missing += page.json["missing"]
        if not page.json["next"]:
            break
        opts["cursor"] = page.json["next"]
        assert resolve(cursor=opts["cursor"]).json["code"] == "other_edition"
    assert [(h["index"], h["paragraph"], h["before"], h["after"]) for h in hits] == [
        (1, 1, "北岸\n", "\n水尺"), (1, 4, "南岸\n", "\n观测"), (3, 0, "", "数据")]
    assert missing == 1


def test_revised_book_overlapping_quotes_and_cache_collision(survey_library, monkeypatch):
    client, save, _ = survey_library
    a = ("urn:manual:a", "水尺", "刻刻")
    root = save("survey", [a])
    ref = cite(client, root)["reference"]
    monkeypatch.setattr(loc, "PAGE_HITS", 1)
    def resolve(**options):
        return client.post(root + "/references/resolve", json={"reference": ref, **options})
    save("survey", [(a[0], a[1], "刻刻刻")])
    page = resolve().json
    assert page["mode"] == "matches" and page["items"][0]["start"] == 0
    second = resolve(cursor=page["next"]).json
    assert not second["next"] and second["items"][0]["start"] == 1
    save("survey", [(a[0], a[1], "刻度")])
    assert resolve(cursor=page["next"]).status_code == 409
    duplicate_cache_key = "r" * 61
    save("survey", [("urn:a" + duplicate_cache_key, "北站", "刻刻"),
                    ("urn:b" + duplicate_cache_key, "南站", "刻刻")])
    assert resolve(cursor=page["next"]).status_code == 409
    assert resolve().json == dict(mode="matches", quote="刻刻", items=[], next="", missing=2)


def test_reference_validation_keeps_the_originals(survey_library):
    client, save, directory = survey_library
    a = ("urn:manual:a", "测站", "图版\n河床测深")
    root = save("station", [a])
    shown = client.get(root + "/chapter/1").json
    before = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
    anchor = dict(url=shown["url"], revision=shown["revision"], paragraph=1)
    for correction in [dict(revision="changed"), dict(paragraph=0), dict(start=-1),
                       dict(start=4), dict(paragraph=True), dict(url="\ud800")]:
        assert client.post(root + "/references", json={"anchor": {**anchor, **correction}}).status_code in (400, 409)
    ref = cite(client, root, paragraph=1)["reference"]
    for damaged in [ref[:-1], ref + "0", ref.replace(":1:", ":6:"), {}, "https://survey.example/a", "x" * 4000]:
        assert client.post(root + "/references/resolve", json={"reference": damaged}).status_code == 400
    assert {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()} == before
