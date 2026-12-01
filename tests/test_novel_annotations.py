"""#046 functional contracts in a temporary offline library, using the actual chapter payload."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
from pathlib import Path
import unicodedata

import pytest

from engine.app_utils import cache_key_of
from server import novel_api, state

QUOTE = "Déjà e\u0301 🙂\nÜber 𠀀"
NOTE = "À relire — œuvre nº 2.\n第二次回读 🎧"


def point(p, n):
    return {"paragraph": p, "offset": n}


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path))
    return app.test_client(), tmp_path


def book(root, key="survey", url="urn:survey:one", *, lines=None, images=None, missing=None):
    directory = root / key
    directory.mkdir()
    chapter = dict(url=url, name="测绘记录", images=images or {}, unavailable_images=missing or [])
    second = dict(url=url + ":appendix", name="附录")
    write_catalog(directory, [chapter, second])
    raw = "测绘记录\n\n   " + "\n\n  ".join(lines if lines is not None else [
        "Préface 𐐷 Déjà e\u0301 🙂", "Über 𠀀 Straße & lumière.", "Fin."])
    cache(directory, chapter["url"], raw)
    cache(directory, second["url"], "附录\n" + QUOTE + "\n其他章节的内容。")
    return "/api/books/" + key, directory, chapter, second


def write_catalog(directory, chapters, source="survey"):
    (directory / "_state.json").write_text(json.dumps(dict(
        book=dict(source_uid=source, book_url="urn:edition:" + source, name="同名的书"), chapters=chapters
    ), ensure_ascii=False), encoding="utf-8")


def cache(directory, url, raw):
    (directory / (cache_key_of(url) + ".cache")).write_text(raw, encoding="utf-8")


def select(c, base, quote=QUOTE, *, occurrence=0, index=1):
    # Reconstruct the reader's original paragraphs independently from API output.
    ch = c.get(base + f"/chapter/{index}").json
    assert ch["downloaded"]
    paragraphs = [s.strip() for s in ch["content"].split("\n") if s.strip()][int(ch["skip_title"]):]
    original = "\n".join(paragraphs)
    begin = -1
    for _ in range(occurrence + 1):
        begin = original.index(quote, begin + 1)
    def position(at):
        prefix = original[:at]
        return point(prefix.count("\n"), len(prefix.rsplit("\n", 1)[-1]))
    return dict(url=ch["url"], chapter_revision=ch["revision"], start=position(begin),
                end=position(begin + len(quote)), quote=quote, color="green", note=NOTE)


def put(c, api, body):
    response = c.post(api, json=body)
    assert response.status_code == 200 and response.json["ok"], response.json
    return response.json["item"]


def listed(c, api, **query):
    response = c.get(api, query_string=query)
    assert response.status_code == 200 and response.cache_control.no_store
    return response.json["items"]


def test_exact_unicode_ranges_crud_and_readback(library):
    from app import app
    c, root = library
    base, directory, chapter, other = book(root)
    api = base + "/annotations"
    assert listed(c, api) == [] and not (directory / "_annotations.sqlite3").exists()
    initial = c.get(base + "/chapter/1").json
    body = select(c, base)
    assert body["start"] == point(0, 10) and body["end"] == point(1, 6)
    # Both UTF-16 endpoints would be different. Also reject NFC substitution.
    for changed in (dict(body, start=point(0, 11)), dict(body, end=point(1, 7)),
                    dict(body, quote=unicodedata.normalize("NFC", QUOTE))):
        assert c.post(api, json=changed).status_code == 409
    assert listed(c, api) == []
    saved = put(c, api, body)
    assert saved == dict(body, id=saved["id"], revision=saved["revision"], title=chapter["name"])
    extra = put(c, api, select(c, base, "其他章节", index=2))
    # New clients and DB connections read the same stored data, without changing the source.
    fresh = app.test_client()
    assert listed(fresh, api) == [saved, extra]
    assert listed(fresh, api, chapter_url=chapter["url"]) == [saved]
    assert listed(fresh, api, chapter_url=other["url"]) == [extra]
    path = api + "/" + saved["id"]
    position = fresh.post(path + "/resolve", json={})
    assert position.json == dict(ok=True, location=dict(
        url=chapter["url"], title=chapter["name"], index=1, revision=initial["revision"],
        start=body["start"], end=body["end"], quote=QUOTE))
    updated = put(fresh, path, dict(revision=saved["revision"], color="rose", note="cœur 🎙️"))
    assert updated["revision"] != saved["revision"]
    assert updated == dict(saved, revision=updated["revision"], color="rose", note="cœur 🎙️")
    assert fresh.delete(path, query_string={"revision": saved["revision"]}).status_code == 409
    assert c.post(path, json=dict(revision=saved["revision"], color="blue", note="旧设备")).status_code == 409
    assert listed(c, api, chapter_url=chapter["url"]) == [updated]
    assert c.delete(path, query_string={"revision": updated["revision"]}).json == {"ok": True}
    assert listed(c, api, chapter_url=chapter["url"]) == [] and listed(c, api) == [extra]
    assert fresh.post(path + "/resolve", json={}).status_code == 404
    assert fresh.post(path, json=dict(revision=updated["revision"], color="rose", note="旧编辑")).status_code == 404
    assert fresh.get(base + "/chapter/1").json == initial


def test_revision_change_relocates_only_unique_context_in_original_chapter(library):
    c, root = library
    base, directory, chapter, other = book(root)
    api = base + "/annotations"
    saved = put(c, api, select(c, base))
    path = api + "/" + saved["id"] + "/resolve"
    write_catalog(directory, [other, dict(chapter, name="测绘勘误")])
    opening = "新导言\nPréface 𐐷 Déjà e\u0301 🙂\nÜber 𠀀 Straße & lumière.\nFin."
    cache(directory, chapter["url"], opening)
    result = c.post(path, json={}).json
    revision = c.get(base + "/chapter/2").json["revision"]
    assert result == dict(ok=True, location=dict(url=chapter["url"], title="测绘勘误", index=2,
        revision=revision, start=point(1, 10), end=point(2, 6), quote=QUOTE))
    for changed in (opening + "\n另一次\n" + QUOTE, "无关前文\n" + QUOTE + "\n无关结尾",
                    opening.replace("Déjà", "Déja"), "本章换成另一篇内容"):
        cache(directory, chapter["url"], changed)
        res = c.post(path, json={})
        assert res.status_code == 409 and not res.json["ok"] and "核对" in res.json["error"]
        assert "location" not in res.json and listed(c, api) == [saved]
    write_catalog(directory, [other])  # The other chapter still contains the exact quote.
    assert c.post(path, json={}).status_code == 409
    assert listed(c, api, chapter_url=chapter["url"]) == [saved]


def test_validation_length_images_and_exact_boundaries(library):
    c, root = library
    lines = ["Alpha", "Planche", "Carte absente", "Z" * 4097]
    base, directory, ch, other = book(root, lines=lines, images={"Planche": {"alt": "水准图"}}, missing=["Carte absente"])
    api = base + "/annotations"
    valid = select(c, base, "Alpha")
    for bad in (dict(valid, start=point(0, True)), dict(valid, start=point(-1, 0)), dict(valid, end=point(0, 6)),
                dict(valid, end=valid["start"]), dict(valid, start=point(2, 1)), dict(valid, color="red"),
                dict(valid, note=None), dict(valid, quote=""), select(c, base, "Z" * 4097),
                select(c, base, "Planche"), select(c, base, "Carte absente"), select(c, base, "Alpha\nPlanche")):
        res = c.post(api, json=bad)
        assert res.status_code == 400 and res.json["error"], bad
    too_long = c.post(api, json=dict(valid, note="🙂" * 2001))
    assert too_long.status_code == 400 and "2000" in too_long.json["error"]
    saved = put(c, api, dict(select(c, base, "Z" * 4096), note="🙂" * 2000, color="yellow"))
    at = api + "/" + saved["id"]
    assert c.post(at, json=dict(revision=saved["revision"], color="blue", note="N" * 2001)).status_code == 400
    assert c.delete(at).status_code == 400 and listed(c, api) == [saved]
    assert c.post(api, data=b" " * (256 * 1024 + 1), content_type="application/json").status_code == 413
    cache(directory, ch["url"], "Alpha\n另一个版本")
    assert c.post(api, json=valid).status_code == 409
    write_catalog(directory, [ch, ch, other])
    assert c.post(at + "/resolve", json={}).status_code == 409


def test_same_title_different_edition_and_concurrent_partial_edits(library):
    from app import app
    c, root = library
    base, directory, ch, other = book(root)
    sibling, _, _, _ = book(root, key="sibling")
    api = base + "/annotations"
    saved = put(c, api, select(c, base))
    sibling_api = sibling + "/annotations"
    assert listed(c, sibling_api) == []
    assert c.post(sibling_api + "/" + saved["id"] + "/resolve", json={}).status_code == 404
    assert c.delete(sibling_api + "/" + saved["id"], query_string={"revision": saved["revision"]}).status_code == 404
    write_catalog(directory, [ch, other], source="replacement")
    assert listed(c, api) == []
    assert c.post(api + "/" + saved["id"] + "/resolve", json={}).status_code == 404
    write_catalog(directory, [ch, other])
    def edit(color):
        return app.test_client().post(api + "/" + saved["id"], json=dict(
            revision=saved["revision"], color=color, note=color)).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["blue", "yellow"])) == [200, 409]
    (latest,) = listed(c, api)
    assert latest["note"] == latest["color"] and latest["revision"] != saved["revision"]


def test_overlap_weak_context_and_explicit_paragraph_separator(library):
    c, root = library
    base, directory, ch, _ = book(root, lines=["Voilà aaaa ici.", "☀️ Café."])
    api = base + "/annotations"
    for quote in ("ici.\n", "\n☀️", "aaaa ici.\n☀️ Café."):
        saved = put(c, api, select(c, base, quote))
        location = c.post(api + "/" + saved["id"] + "/resolve", json={}).json["location"]
        assert (location["start"], location["end"], location["quote"]) == (saved["start"], saved["end"], quote)
    repeated = put(c, api, select(c, base, "aaa", occurrence=1))
    cache(directory, ch["url"], "前言\nVoilà aaaa ici.\n☀️ Café.")
    assert c.post(api + "/" + repeated["id"] + "/resolve", json={}).status_code == 409
    cache(directory, ch["url"], "🙂 unique !")
    weak = put(c, api, select(c, base, "unique"))
    cache(directory, ch["url"], "🙂 unique !\n新段")
    assert c.post(api + "/" + weak["id"] + "/resolve", json={}).status_code == 409


def test_lost_twin_with_identical_context_never_becomes_the_surviving_copy(library):
    c, root = library
    span = "Écart 🧭"
    block = "L" * 45 + span + "R" * 45
    base, directory, chapter, _ = book(root, lines=[block, "分隔", block])
    api = base + "/annotations"
    selected = put(c, api, select(c, base, span, occurrence=1))
    url = api + "/" + selected["id"] + "/resolve"
    assert c.post(url, json={}).json["location"]["start"] == point(2, 45)
    cache(directory, chapter["url"], block)
    response = c.post(url, json={})
    assert response.status_code == 409 and "location" not in response.json


def test_imported_original_and_marks_survive_a_fresh_service_process(library):
    c, root = library
    original = "Première mesure\r\nPréface 𐐷 Déjà e\u0301 🙂\r\nÜber 𠀀 Straße & lumière.".encode("utf-16")
    imported = c.post("/api/books/import", query_string={"filename": "Édition.txt"}, data=original)
    assert imported.status_code == 201
    key = imported.json["key"]
    base = "/api/books/" + key
    api = base + "/annotations"
    item = put(c, api, select(c, base))
    src = """
import json, sys
from app import app
from server import novel_api
novel_api.BOOKS_DIR = sys.argv[1]
client = app.test_client()
items = client.get(sys.argv[2]).get_json()
location = client.post(sys.argv[2] + "/" + sys.argv[3] + "/resolve", json={}).get_json()
print(json.dumps([items, location]))
"""
    repo = Path(__file__).resolve().parents[1]
    proc = subprocess.run([sys.executable, "-B", "-c", src, str(root), api, item["id"]],
                          cwd=repo, capture_output=True, text=True, check=True, timeout=30,
                          env={**os.environ, "WR_DATA_DIR": str(root / ".service-data"), "WR_DEFER_INIT": "1",
                               "WR_SOURCES_DIR": str(root / ".service-sources"), "WR_DISABLE_BACKGROUND": "1"})
    stored, resolved = json.loads(proc.stdout.strip().splitlines()[-1])
    assert stored == {"ok": True, "items": [item]}
    assert resolved["location"]["quote"] == QUOTE and resolved["location"]["end"] == item["end"]
    assert c.get(base + "/original").data == original
