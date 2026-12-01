import json

from novel_detail_web_actions import open_novel_tools

from manga_detail_web_actions import open_manga_tools

import pytest
from app import app
from server import manga_api, novel_api, state


@pytest.fixture
def books(tmp_path, monkeypatch):
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path))
    for key, name, author, tags in [
        ("start", "第一本", "作者甲", ["奇幻"]), ("same", "续集", "作者甲", ["奇幻"]),
        ("unrelated", "第一本", "作者乙", ["外语"]), ("genre", "异世界", "作者乙", ["奇幻"]),
        ("old", "旧藏", "", [])
    ]:
        folder = tmp_path / key
        folder.mkdir()
        (folder / "_state.json").write_text(json.dumps(dict(book=dict(name=name, author=author, tags=tags),
                                                          chapters=[])))
    return tmp_path


def test_novel_match_identity_order_and_refresh(books):
    client = app.test_client()
    def matches():
        return client.get("/api/related?kind=novel&key=start").json["entries"]
    assert [r["key"] for r in matches()] == ["same", "genre"]
    assert matches()[0]["authors"] == ["作者甲"]
    path = books / "genre" / "_state.json"
    path.write_text(json.dumps(dict(book=dict(name="异世界", author="另一位作者"))))
    assert [r["key"] for r in matches()] == ["same"]
    assert not client.get("/api/related?kind=novel&key=old").json["has_metadata"]


def test_related_dialog_navigation(books, reader_browser):
    base, page = reader_browser
    page.goto(base + "/novel_detail?key=start&name=第一本")
    open_novel_tools(page)
    page.locator("#related-button").click()
    page.get_by_role("link", name="续集", exact=False).click()
    assert "key=same" in page.url
    page.go_back()
    open_novel_tools(page)
    page.locator("#related-button").click()
    page.get_by_role("dialog").get_by_text("异世界").wait_for(state="visible")


def test_withdrawn_edition_hidden_in_local_recommendations_preserves_private_copy(books):
    client = app.test_client()
    path = books / "same" / "_state.json"
    data = json.loads(path.read_text())
    data["book"].update(source_uid="catalog", book_url="https://www.gutenberg.org/ebooks/14838")
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    # A private edition with the same display metadata has an independent identity.
    private = books / "private-edition"
    private.mkdir()
    data["book"].update(source_uid="local", book_url="urn:webnovel:local:survey")
    (private / "_state.json").write_text(json.dumps(data))
    matches = client.get("/api/related?kind=novel&key=start").json["entries"]
    assert [row["key"] for row in matches] == ["private-edition", "genre"]
    from_saved = client.get("/api/related?kind=novel&key=same").json["entries"]
    assert {row["key"] for row in from_saved} == {"private-edition", "start", "genre"}
    assert client.get("/api/books/same").json["name"] == "续集"
    assert path.read_bytes() == original


def test_source_and_local_recommendations(monkeypatch, tmp_path):
    library = tmp_path / "library.json"
    library.write_text(json.dumps([
        dict(source="copymanga_web", comic_id="one", author="甲", title="本书"),
        dict(source="copymanga", comic_id="two", author="甲", title="另一本"),
        dict(source="copymanga_web", comic_id="two", author="甲", title="重复记录"),
        dict(source="baozi", comic_id="mankexingqitian-zhiyinmanke.html", author="甲", title="旧版"),
    ]))
    for var, name in [("MANGA_LIBRARY_FILE", library), ("MANGA_CACHE_DIR", tmp_path / "cache"),
                      ("MANGA_DOWNLOADS_DIR", tmp_path / "downloads")]:
        monkeypatch.setattr(manga_api, var, str(name))
    rows = app.test_client().get("/api/related?kind=manga&source=copymanga&key=one&author=甲").json["entries"]
    assert [(row["key"], row["local"]) for row in rows] == [("two", True)]
    results = manga_api._source_recommendations([dict(id="one", title="本书"), dict(id="two", title="推荐"),
                                                dict(id="two", title="重复")], "copymanga", "one")
    assert [r["id"] for r in results] == ["two"]


def test_source_recommendation_opens_when_local_index_unavailable(reader_browser):
    base, page = reader_browser
    def detail(route):
        key = route.request.url.split("/")[-1].split("?")[0]
        data = dict(id=key, comic_id=key, title="候选作品" if key == "two" else "原作",
                    source="mangadex", chapters=[dict(id="ch1", name="第一话")], downloaded=[],
                    recommend=[dict(id="two", title="候选作品", cover="")] if key == "one" else [])
        route.fulfill(json=data)
    page.route("**/api/manga/mangadex/one*", detail)
    page.route("**/api/manga/mangadex/two*", detail)
    page.route("**/api/related?**", lambda route: route.fulfill(status=503, json=dict(error="书库暂不可用")))
    page.goto(base + "/manga_detail?source=mangadex&id=one")
    open_manga_tools(page)
    page.locator("#related-button").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("书库暂不可用").wait_for()
    dialog.get_by_role("link", name="候选作品").click()
    assert "id=two" in page.url and "catalog=local" not in page.url
