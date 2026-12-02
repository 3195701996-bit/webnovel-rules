"""Review and restore repeated chapter-edge lines through the normal book and export routes."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
from threading import Barrier
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import test_novel_cleaning_rules as rules_fixture
from engine import repeated_footers
from engine.chapter_edges import edges, line_key, trim_edges
from engine.cleaning_review import chapter_id, kept_ids

library = rules_fixture.library
PROMO = "潮汐通讯下一站见，蓝色信封今天照常投递。"
VOW = "只要潮水还在，我们就会守住灯塔。"


def body(index, footer=PROMO):
    return f"旧称的航路\r\n\r\n航海员在第 {index} 站翻开日记。\r\n第 {index} 盏灯亮了。\r\n{footer}\r\n"


def selection(client, base, text=PROMO):
    response = client.get(base + "/repeated")
    assert response.status_code == 200 and response.cache_control.no_store
    summary = response.json
    group = next(item for item in summary["items"] if item["text"] == text)
    return {"revision": summary["revision"], "group": group["id"], "exclude": []}


def export_text(client, book, fmt):
    params = {"layout": "reader"} if fmt == "txt" else {}
    version = client.get(book + "/" + fmt + "/preview", query_string=params).json["revision"]
    response = client.get(book + "/" + fmt, query_string={**params, "revision": version})
    assert response.status_code == 200
    if fmt == "txt":
        return response.data.decode("utf-8-sig")
    with ZipFile(BytesIO(response.data)) as package:
        rootfile = ET.fromstring(package.read("META-INF/container.xml")).find(".//{*}rootfile")
        opf = PurePosixPath(rootfile.attrib["full-path"])
        doc = ET.fromstring(package.read(str(opf)))
        manifest = {item.attrib["id"]: item.attrib["href"] for item in doc.findall(".//{*}manifest/{*}item")}
        chapter_text = []
        for ref in doc.findall(".//{*}spine/{*}itemref"):
            page = ET.fromstring(package.read(str(opf.parent / manifest[ref.attrib["idref"]])))
            chapter_text.append("\n".join(page.find("{*}body").itertext()))
    assert len(chapter_text) == 100
    return "\n".join(chapter_text)


def test_actual_txt_epub_and_full_batch_restore(library):
    client, create = library
    originals = [body(i, PROMO if i <= 80 else VOW if i <= 92 else f"这里记录第 {i} 次返航。")
                 for i in range(1, 101)]
    base, files = create("voyage", bodies=originals)
    summary = client.get(base + "/repeated").json
    assert summary["scanned"] == 100
    assert [(g["text"], g["chapters"], g["hits"]) for g in summary["items"]] == [(PROMO, 80, 80), (VOW, 12, 12)]
    assert client.get(base + "/batches").json["items"] == []
    payload = selection(client, base)
    group_url = base + "/repeated/" + payload["group"]
    observations = []
    for page in range(1, 5):
        details = client.get(group_url, query_string={"revision": payload["revision"], "page": page}).json
        assert details["pages"] == 4 and details["total"] == 80
        observations.extend(details["items"])
    assert [o["index"] for o in observations] == list(range(1, 81))
    assert all(o["position"] == "章末" and f'第 {o["index"]} 盏灯' in o["before"] for o in observations)
    assert all(f.read_bytes() == raw.encode() for f, raw in zip(files, originals, strict=True))
    result = client.post(base + "/repeated", json=payload)
    assert result.status_code == 200, result.json
    assert result.json["changed"] == result.json["removed"] == 80 and not result.json["failed"]
    assert result.json["txt_rebuilt"]
    assert client.post(base + "/repeated", json=payload).status_code == 409
    for f, raw in zip(files, originals, strict=True):
        assert f.read_bytes() == raw.replace(PROMO + "\r\n", "").encode()
    for fmt in ("epub", "txt"):
        artifact = export_text(client, base.removesuffix("/reclean"), fmt)
        assert PROMO not in artifact and artifact.count(VOW) == 12
        assert re.findall(r"第(\d+)章", artifact) == list(map(str, range(1, 101)))
        assert all(f"航海员在第 {i} 站" in artifact for i in range(1, 101))
    batch = base + "/batches/" + result.json["batch_id"]
    rows = client.get(batch).json["items"]
    restore = client.post(batch + "/restore", json={"ids": [r["id"] for r in rows]})
    assert restore.json["restored"] == 80 and restore.json["txt_rebuilt"]
    assert [f.read_bytes() for f in files] == [raw.encode() for raw in originals]
    assert selection(client, base) == payload


def test_only_confirmed_occurrences_and_book(library):
    client, create = library
    texts = [body(1), body(2), body(3), "第一段单独存在。\n" + PROMO + "\n他们继续谈论海风。"]
    base, files = create("bookA", bodies=texts)
    other, _ = create("bookB", bodies=texts)
    payload = selection(client, base)
    endpoint = base + "/repeated"
    assert client.get(endpoint + "/" + payload["group"]).status_code == 409
    assert client.get(endpoint, query_string={"page": 2}).status_code == 400
    assert client.post(other + "/repeated", json=payload).status_code == 409
    assert client.post(endpoint, json={**payload, "exclude": ["foreign"]}).status_code == 409
    matches = client.get(endpoint + "/" + payload["group"], query_string={"revision": payload["revision"]}).json["items"]
    assert client.post(endpoint, json={**payload, "exclude": [r["id"] for r in matches]}).status_code == 400
    assert client.get(base + "/batches").json["items"] == []
    result = client.post(endpoint, json={**payload, "exclude": [matches[1]["id"]]})
    assert result.json["changed"] == result.json["removed"] == 2
    assert [PROMO in f.read_text() for f in files] == [False, True, False, True]


def test_cache_change_during_confirmation_rejects_whole_batch(library, monkeypatch):
    client, create = library
    base, files = create("drift", bodies=[body(i) for i in range(3)])
    payload = selection(client, base)
    original_scan = repeated_footers.scan
    changed = files[2].read_text().replace("翻开日记", "合上日记")

    def change_after_scan(directory, chapters, *, fresh=False):
        snapshot = original_scan(directory, chapters, fresh=fresh)
        if fresh:
            files[2].write_text(changed)
        return snapshot

    monkeypatch.setattr(repeated_footers, "scan", change_after_scan)
    assert client.post(base + "/repeated", json=payload).status_code == 409
    assert client.get(base + "/batches").json["items"] == []
    assert all(PROMO in f.read_text() for f in files)
    assert files[2].read_text() == changed


def test_concurrent_confirmation_and_partial_write_recovery(library, monkeypatch):
    client, create = library
    base, files = create("concurrent", bodies=[body(i) for i in range(5)])
    payload = selection(client, base)
    save_cache = repeated_footers.save_cleaned_cache

    def fail_one(directory, name, *args, **kwargs):
        if name == files[2].name:
            raise OSError("fixture disk failure")
        return save_cache(directory, name, *args, **kwargs)

    monkeypatch.setattr(repeated_footers, "save_cleaned_cache", fail_one)
    start = Barrier(2)

    def submit(_):
        with client.application.test_client() as c:
            start.wait(timeout=10)
            r = c.post(base + "/repeated", json=payload)
            return r.status_code, r.json

    with ThreadPoolExecutor(2) as pool:
        replies = sorted(pool.map(submit, range(2)))
    assert [s for s, _ in replies] == [200, 409]
    result = replies[0][1]
    assert result["changed"] == 4 and [r["index"] for r in result["failed"]] == [3]
    batch = base + "/batches/" + result["batch_id"]
    rows = client.get(batch).json["items"]
    assert client.post(batch + "/restore", json={"ids": [r["id"] for r in rows]}).json["restored"] == 4
    assert [f.read_bytes() for f in files] == [body(i).encode() for i in range(5)]
    monkeypatch.setattr(repeated_footers, "save_cleaned_cache", save_cache)
    assert client.post(base + "/repeated", json=selection(client, base)).json["changed"] == 5


def test_rule_refresh_preserves_confirmed_trims(library):
    client, create = library
    base, files = create("rules", bodies=[body(i).replace("航海员", "旧港的航海员") for i in range(3)])

    def change_rule(replacement):
        rules = [rules_fixture.rule("literal", "旧港", replacement)]
        assert rules_fixture.save(client, base, rules).status_code == 200
        result = rules_fixture.confirm(client, base, client.post(base).json)
        assert result.status_code == 200 and result.json["changed"] == 3

    change_rule("北港")
    assert client.post(base + "/repeated", json=selection(client, base)).json["removed"] == 3
    change_rule("南港")
    assert all("南港" in f.read_text() and PROMO not in f.read_text() for f in files)


def test_ambiguous_files_and_kept_chapters_are_excluded(library):
    client, create = library
    base, files = create("editions", bodies=[body(i) for i in range(6)])
    directory = files[0].parent
    path = directory / "_state.json"
    state = json.loads(path.read_text())
    state["chapters"].append(state["chapters"][0])
    path.write_text(json.dumps(state))
    assert not kept_ids(directory)
    exceptions = directory.parent.parent / "novel_cleaning_exceptions.json"
    exceptions.write_text(json.dumps({directory.name: [chapter_id(state["chapters"][1])]}))
    files[2].unlink()
    summary = client.get(base + "/repeated").json
    assert summary["scanned"] == 3 and summary["items"][0]["chapters"] == 3
    payload = selection(client, base)
    exceptions.write_text("{}")
    assert client.post(base + "/repeated", json=payload).status_code == 409


def test_heading_image_and_entire_refrain_are_retained():
    chapter = {"name": "潮汐档案", "images": {"〔插图 1〕": {}}}
    assert list(edges([VOW, VOW], chapter)) == []
    assert list(edges(["潮汐档案", "〔插图 1〕", PROMO], chapter)) == []
    raw = "潮汐档案\r\n〔插图 1〕\r\n" + PROMO + "\r\n正文留下真实足迹。\r\n" + PROMO + "\r\n"
    both = [["章首", line_key(PROMO)], ["章末", line_key(PROMO)]]
    assert trim_edges(raw, chapter, both) == "潮汐档案\r\n〔插图 1〕\r\n正文留下真实足迹。\r\n"
