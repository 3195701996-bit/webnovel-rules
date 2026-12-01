import json

from engine import annotation_archive
from test_annotation_archives import changed, create, manifest
from test_book_transfer import confirm, export, libraries as libraries, stage
from test_novel_annotations import listed, put, select


def set_tags(c, api, item, tags):
    return c.post(f"{api}/{item['id']}/tags", json={"revision": item["revision"], "tags": tags})


def test_legacy_notes_cas_private_exports_and_archives(libraries, tmp_path):
    c, use = libraries
    root = use("source")
    key, api, old, _ = create(c)
    legacy = export(c, kind="novel", key=key)
    old_row = manifest(legacy)["personal"]["annotations"]["items"][0]
    assert "tags" not in old_row
    for invalid in (None, "专题", ["\n"], ["a\u2028b"], ["\u200b"], [0], ["字" * 33], ["a"] * 13):
        assert set_tags(c, api, old, invalid).status_code == 400
    assert listed(c, api) == [old]
    reply = set_tags(c, api, old, ["  水文  ", "Cafe\u0301", "CAFÉ"])
    assert reply.status_code == 200
    mark = reply.json["item"]
    assert mark == {**old, "revision": mark["revision"], "tags": ["水文", "Café"]}
    assert mark["revision"] != old["revision"] and set_tags(c, api, old, []).status_code == 409
    assert set_tags(c, api, mark, mark["tags"]).json["item"] == mark
    mark = put(c, api + "/" + mark["id"], {"revision": mark["revision"], "color": "rose", "note": "晚间校对"})
    assert mark["tags"] == ["水文", "Café"]
    shared = c.post(api + "/export", json={"items": [{"id": mark["id"], "revision": mark["revision"]}]}).json
    assert "水文" not in json.dumps(shared, ensure_ascii=False) and "tags" not in shared["items"][0]
    package = export(c, kind="novel", key=key)
    staging = tmp_path / "config-backup"
    staging.mkdir()
    annotation_archive.write_backup(root, staging)
    (member,) = staging.glob("novel_annotations/*.json")
    name = member.relative_to(staging)
    raw = member.read_bytes()
    assert json.loads(raw)["items"][0]["tags"] == mark["tags"]
    use("other")
    broken = changed(package, lambda m: m["personal"]["annotations"]["items"][0].update(tags=["bad\nlabel"]))
    assert c.post("/api/transfer/import", data=broken).status_code == 400
    assert confirm(c, stage(c, package)).json["ok"]
    assert listed(c, api) == [mark]
    cleared = set_tags(c, api, mark, []).json["item"]
    assert cleared["tags"] == [] and cleared["revision"] != mark["revision"]
    assert confirm(c, stage(c, package)).json["ok"] and listed(c, api)[0].get("tags", []) == []
    dest = use("backup")
    assert confirm(c, stage(c, changed(legacy, lambda m: m["personal"].pop("annotations")))).json["ok"]
    target = dest / name
    target.parent.mkdir()
    target.write_text(annotation_archive.restore_json(str(dest), name.stem, raw.decode()), encoding="utf-8")
    result = c.get("/api/annotations/topics", query_string={"tag": "CAFÉ"}).json
    assert result["active_tag"] == "Café" and result["total"] == 1
    assert result["items"] == [{**mark, "book_key": key, "book_title": "同名"}]
    assert not target.exists()
    assert c.delete(api + "/" + mark["id"], query_string={"revision": mark["revision"]}).json["ok"]
    assert c.get("/api/annotations/topics").json["topics"] == []
    use("legacy")
    assert confirm(c, stage(c, legacy)).json["ok"] and listed(c, api) == [old]


def test_topic_counts_pagination_and_exact_matching(libraries):
    c, use = libraries
    use("library")
    _, api, first, _ = create(c)
    base = api.removesuffix("/annotations")
    body = select(c, base)
    for idx in range(32):
        mark = first if idx == 0 else put(c, api, body)
        assert set_tags(c, api, mark, ["水文档案" if idx == 0 else "水文"]).status_code == 200
    route = "/api/annotations/topics"
    page1 = c.get(route, query_string={"tag": "水文"}).json
    page2 = c.get(route, query_string={"tag": "水文", "page": 2}).json
    assert page1["topics"] == page2["topics"] == [{"tag": "水文", "count": 31}, {"tag": "水文档案", "count": 1}]
    assert page1["total"] == page2["total"] == 31 and page1["pages"] == page2["pages"] == 2
    assert len({row["id"] for row in page1["items"] + page2["items"]}) == 31
    assert c.get(route + "?page=-1").status_code == 400
