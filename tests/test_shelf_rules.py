import json

import pytest

from server import shelf_rules


def test_compound_terms_phrases_scopes_and_negative_tokens():
    row = dict(kind="novel", status="reading", title="O'Brien's WORLD  of work",
               author=["Joan Chen", "叶一"], tags=["人物", "社会史"])
    for q in ('"world of work" author:“Joan Chen” tag:社会 -tag:传奇', "o'brien -工程",
              '“ＷＯＲＬＤ OF” 人物', 'author:叶 -author:"Joan Li"'):
        assert shelf_rules.matches(shelf_rules.validate_rule({"q": q}), row), q
    for q in ('"work Joan"', '"world work"', "title:Joan", 'tag:"人物 社会史"', "-tag:社会"):
        assert not shelf_rules.matches(shelf_rules.validate_rule({"q": q}), row), q


@pytest.fixture
def api(tmp_path, monkeypatch):
    import app
    from server import state, shelves
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(state, "BOOKS_DIR", str(tmp_path / "books"))
    catalog = {}
    monkeypatch.setattr(shelves, "_catalog", lambda groups: catalog)
    return app.app.test_client(), catalog


def test_dynamic_rule_survives_reload_membership_changes_and_conflicts(api, tmp_path):
    from server import shelves
    client, catalog = api
    root = "/api/shelves"
    rule = {"q": 'tag:技术 -导论', "kind": "novel", "status": "reading"}
    def change(op, **data):
        return client.post(root, json=dict(op=op, **data))
    group = change("create", name="在读专著", rule=rule).json["id"]
    path = f"{root}/{group}"
    assert change("create", name="在读专著", rule=rule).json["id"] == group
    assert change("create", name="在读专著").status_code == 409
    assert client.get(path).json["total"] == 0
    item = dict(kind="novel", key="one", title="专利法", author="林志", tags=["技术"], status="reading")
    ident = shelves._entry(item)[0]
    catalog[ident] = item
    assert client.get(path).json["entries"][0]["key"] == "one"
    assert client.get(root + "/search", query_string=rule).json["entries"][0]["key"] == "one"
    assert client.get(path + "/pick?q=专利").json["entry"]["key"] == "one"
    summaries = client.get(root, query_string=dict(kind="novel", key="one")).json["groups"]
    smart, = [row for row in summaries if row["id"] == group]
    assert smart["contains"] and smart["rule"] == rule and smart["count"] == 1
    for op in ("move", "remove", "add"):
        assert change(op, id=group, item=item, revision=0, position=1).status_code == 409
    item["status"] = "paused"
    assert client.get(path).json["total"] == 0
    changed_rule = dict(rule, status="paused")
    assert change("rule", id=group, revision=0, rule=changed_rule).json["revision"] == 1
    assert change("rule", id=group, revision=0, rule=rule).status_code == 409
    assert change("rule", id="later", revision=0, rule=rule).status_code == 409
    assert client.get(path).json["group"]["count"] == 1
    del catalog[ident]
    assert client.get(path).json["total"] == 0
    saved = json.loads((tmp_path / "personal_shelves.json").read_text())["groups"][group]
    assert saved["rule"] == changed_rule and saved["entries"] == {}


def test_catalog_paging_same_name_different_editions_and_quoted_query(api):
    from server import shelves
    client, catalog = api
    for i in reversed(range(82)):
        row = dict(kind="manga", source="a", key=f"k{i:02}", title="夜 班", tags=["工业"], status="unstarted")
        catalog[shelves._entry(row)[0]] = row
    def page(number):
        return client.get("/api/shelves/search", query_string={"q": '"夜 班" tag:工业', "page": number}).json
    first, last = page(1), page(100)
    assert first["total"] == 82 and last["pages"] == last["page"] == 3
    assert [entry["key"] for entry in last["entries"]] == ["k80", "k81"]
    assert page(2)["entries"][0]["key"] == "k40"
    assert client.get("/api/shelves/search?page=bad").status_code == 400


@pytest.mark.parametrize("rule", [{"q": '"abc'}, {"q": "a"*513}, {"q": "tag:"},
                                 {"kind": "bogus"}, {"status": []}, {"q": 50}, {"q": "-"},
                                 {"q": " ".join(["a"]*33)}, {"typo": "x"}])
def test_invalid_rules_do_not_change_manual_shelves(api, rule):
    client, _ = api
    r = client.post("/api/shelves", json=dict(op="create", name="无效条件", rule=rule))
    assert r.status_code == 400 and r.json["error"]
    assert len(client.get("/api/shelves").json["groups"]) == 1


def test_transferred_manual_shelf_sharing_a_rule_name_remains_manual(api):
    from server.transfer_data import _restore_groups
    client, _ = api
    new = client.post("/api/shelves", json=dict(op="create", name="专著", rule={"kind": "manga"})).json
    saved = {"builtin": False, "name": "专著", "hidden": True,
             "item": {"kind": "novel", "key": "ed", "title": "工业简史"}}
    for _ in range(2):
        _restore_groups({"personal": {"shelves": [saved]}})
    all_groups = client.get("/api/shelves?include_hidden=1").json["groups"]
    assert len(all_groups) == 3
    smart = next(g for g in all_groups if g["id"] == new["id"])
    restored = next(g for g in all_groups if g["name"] == "专著（导入）")
    assert smart["count"] == 0 and smart["rule"]["kind"] == "manga"
    assert restored["hidden"] and restored["count"] == 1 and "rule" not in restored


def test_metadata_survives_readding_an_old_edition_and_book_transfer(api):
    from server.transfer_data import _restore_groups
    client, _ = api
    root = "/api/shelves"
    work = dict(kind="novel", title="远洋航运史", source="press", url="https://example.org/sea")
    changed = dict(work, author="安南", tags="经济史、航海，航海")
    for item, rev in ((work, 1), (changed, 2), (changed, 2)):
        result = client.post(root, json=dict(op="add", id="later", item=item))
        assert result.status_code == 200 and result.json["revision"] == rev
    row, = client.get(root + "/later").json["entries"]
    assert row["source"] == "press" and not row["cached"] and row["tags"] == ["经济史", "航海"]
    _restore_groups({"personal": {"shelves": [{"builtin": False, "name": "文集", "item": row}]}})
    gid = client.get(root).json["groups"][1]["id"]
    restored, = client.get(root + "/" + gid).json["entries"]
    assert (restored["author"], restored["tags"]) == (row["author"], row["tags"])
