"""Exercise the same catalog, source selections and strict deep link used on both clients."""

from test_novel_annotations import book, cache, put, select, write_catalog
from test_novel_annotations import library as library
from engine import reading_mind_map as mind


def test_map_links_two_selected_chapters_and_resolves_exact_unicode_after_reorder(library):
    c, root = library
    base, directory, first, second = book(root)
    foreign, *_ = book(root, key="other", url="urn:else")
    hidden = dict(url="urn:larboard", name="未选")
    chapters = [first, hidden, second]
    write_catalog(directory, chapters)
    cache(directory, first["url"], "测绘记录\n" + "🌊" * 130 + "灯塔记录着雾。\n后记")
    cache(directory, second["url"], "附录\n清晨，灯塔熄灭。")
    cache(directory, hidden["url"], "灯塔秘密")
    picker = c.get(base + "/mind-map/chapters?q=附录").json
    assert picker["total"] == 1 and picker["items"] == [dict(index=3, title="附录", url=second["url"])]
    selection = dict(edition=picker["edition"], chapters=[second["url"], first["url"]], topics=["灯塔", "沉船"])
    response = c.post(base + "/mind-map", json=selection)
    assert response.status_code == 200 and response.cache_control.no_store
    graph = response.json
    assert [b["url"] for b in graph["chapters"]] == [first["url"], second["url"]]
    assert graph["unavailable"] == []
    links, absent = graph["topics"]
    assert links["label"] == "灯塔" and len(links["passages"]) == 2
    assert absent == dict(label="沉船", passages=[])
    nodes = {n["id"]: n for b in graph["chapters"] for n in b["passages"]}
    assert all("灯塔" in nodes[k]["label"] for k in links["passages"])
    assert "灯塔秘密" not in response.get_data(as_text=True)
    assert "灯塔" not in nodes[graph["chapters"][0]["passages"][0]["id"]]["topics"]
    target = nodes[links["passages"][0]]["anchor"]
    assert target["start"] > 0
    write_catalog(directory, [hidden, second, first])

    def resolve(path):
        return c.post(path + "/locations/resolve", json={"anchor": target, "read": True})

    reopened = resolve(base).json
    assert reopened["count"] == 1 and reopened["chapter"]["index"] == 3
    assert reopened["items"][0] == dict(target, index=3)
    assert resolve(foreign).status_code == 409
    cache(directory, first["url"], "测绘记录\n" + "🌊" * 130 + "灯塔记录着雾。\n新结尾")
    assert resolve(base).status_code == 409
    write_catalog(directory, chapters, source="second-edition")
    assert c.post(base + "/mind-map", json=selection).status_code == 409


def test_automatic_topics_use_actual_definitions_work_titles_and_reader_tags(library):
    c, root = library
    base, directory, first, second = book(root)
    for chapter in (first, second):
        cache(directory, chapter["url"], "灯光闪动。\n潮汐是指海水的周期变化。\n船长翻开了《北航记》。")
    for i in (1, 2):
        mark = put(c, base + "/annotations", select(c, base, "灯光", index=i))
        put(c, base + "/annotations/" + mark["id"] + "/tags", dict(revision=mark["revision"], tags=["归航"]))
    edition = c.get(base + "/mind-map/chapters").json["edition"]
    selected = dict(edition=edition, chapters=[first["url"], second["url"]])
    graph = c.post(base + "/mind-map", json=selected).json
    assert {t["label"]: len(t["passages"]) for t in graph["topics"]} == {"潮汐": 2, "北航记": 2, "归航": 2}
    assert all("topics" in n for b in graph["chapters"] for n in b["passages"])
    cache(directory, first["url"], "移动了\n灯光闪动。")
    graph = c.post(base + "/mind-map", json=selected).json
    assert len(next(t["passages"] for t in graph["topics"] if t["label"] == "归航")) == 1


def test_map_skips_ambiguous_files_missing_images_and_opens_only_selected_chapters(library, monkeypatch):
    c, root = library
    base, directory, first, _ = book(root)
    rows = [dict(url=f"urn:chart:{i}", name=f"海图 {i}") for i in range(1204)]
    first["images"] = {"插画占位": {"file": "figure.png"}}
    first["unavailable_images"] = ["遗失图"]
    rows += [first, dict(url="urn:bad?a", name="重复文件 A"), dict(url="urn:bad/a", name="重复文件 B")]
    write_catalog(directory, rows)
    cache(directory, first["url"], "测绘记录\n插画占位\n遗失图\n第一个海岬")
    seen = []
    previous = mind.novel_recap._chapter

    def watch(directory, chapters, index, urls, ambiguous):
        seen.append(index)
        return previous(directory, chapters, index, urls, ambiguous)

    monkeypatch.setattr(mind.novel_recap, "_chapter", watch)
    picker = c.get(base + "/mind-map/chapters?page=25").json
    assert seen == [] and (picker["pages"], picker["total"], len(picker["items"])) == (25, 1207, 7)
    selected = [first["url"], rows[6]["url"], "urn:lost", "urn:bad?a"]
    selection = dict(edition=picker["edition"], chapters=selected)
    reply = c.post(base + "/mind-map", json=selection).json
    assert len(seen) == 3 and set(seen) == {7, 1205, 1206}
    assert {v["url"] for v in reply["unavailable"]} == set(selected[1:])
    assert [n["label"] for n in reply["chapters"][0]["passages"]] == ["第一个海岬"]
    assert not (directory / "_annotations.sqlite3").exists()
    for body in (
        dict(selection, chapters=[]),
        dict(selection, chapters=[1]),
        dict(selection, topics=["a"] * 9),
        dict(selection, chapters=selected * 2),
        dict(selection, topics="海"),
        dict(selection, chapters=["x"] * 25),
    ):
        assert c.post(base + "/mind-map", json=body).status_code == 400
    assert c.get(base + "/mind-map/chapters?page=bad").status_code == 400


def test_literal_topic_boundaries_preserve_original_unicode_offsets(library):
    c, root = library
    base, directory, first, _ = book(root)
    cache(
        directory,
        first["url"],
        "\n".join(
            ["seated, overseas, season", "x" * 140 + "。sea与灯塔。", "Résumé et mer.", "飞向大海与海岸。"]
        ),
    )
    picker = c.get(base + "/mind-map/chapters").json
    graph = c.post(
        base + "/mind-map",
        json=dict(edition=picker["edition"], chapters=[first["url"]], topics=["sea", "résumé", "大海"]),
    ).json
    nodes = {node["id"]: node["anchor"] for node in graph["chapters"][0]["passages"]}
    linked = {t["label"]: [nodes[k] for k in t["passages"]] for t in graph["topics"]}
    assert [a["paragraph"] for a in linked["sea"]] == [1]
    assert "sea与灯塔" in linked["sea"][0]["quote"]
    assert [a["paragraph"] for a in linked["résumé"]] == [2]
    assert [a["paragraph"] for a in linked["大海"]] == [3]
