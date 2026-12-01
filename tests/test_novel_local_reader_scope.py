"""The downloaded shelf preserves edition indices while reading a sparse local catalog."""
from novel_reader_controls import open_chapter_steps, reveal_reader_tools
import json
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def partial_book(reader_browser, tmp_path, monkeypatch):
    from server import novel_api, state

    base, page = reader_browser
    books = tmp_path / "books"
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    file = write_book(books, "field", "灯塔值班簿", [
        (f"第{i}章 交班记录", f"第{i}次灯阵校准。" if i in (2, 5, 7) else None)
        for i in range(1, 9)])
    data = json.loads(file.read_text())
    data["book"].update(source_uid="survey", book_url="https://survey.invalid/field")
    file.write_text(json.dumps(data))
    reads, writes, errors = [], [], []
    def observe(request):
        path = urlsplit(request.url).path
        if "/chapter/" in path and request.method == "GET":
            reads.append((int(path.rsplit("/", 1)[-1]), parse_qs(urlsplit(request.url).query)))
        if request.method == "POST":
            writes.append(path)
    page.on("request", observe)
    page.on("pageerror", lambda error: errors.append(str(error)))
    yield base, page, data["chapters"], reads, writes
    assert not errors


@pytest.mark.parametrize("mobile", [False, True])
def test_sparse_local_navigation_then_full_catalog(partial_book, mobile):
    base, page, chapters, reads, writes = partial_book
    page.set_viewport_size(dict(width=390 if mobile else 1280, height=800))
    page.goto(base + "/novel_detail?key=field&catalog=local")
    expect(page.locator("#chap-list .chap-item")).to_have_count(3)
    full = page.get_by_role("link", name="查看完整目录").get_attribute("href")
    page.get_by_role("button", name="开始阅读", exact=False).click()
    expect(page.locator("#paper h1")).to_have_text("第2章 交班记录")
    assert parse_qs(urlsplit(page.url).query)["catalog"] == ["local"]
    expect(page.locator("#chapter-list .ch")).to_have_count(3)
    assert page.locator("#chapter-list .ch").evaluate_all("els => els.map(e => e.dataset.chIdx)") == ["2", "5", "7"]
    expect(page.locator("#nav-info")).to_have_text("本地 1 / 3")
    expect(page.locator("#btn-prev")).to_be_disabled()
    open_chapter_steps(page)
    next_page = page.locator("#m-next" if mobile else "#btn-next")
    next_page.click()
    expect(page.locator("#paper h1")).to_have_text("第5章 交班记录")
    open_chapter_steps(page)
    next_page.click()
    expect(page.locator("#paper h1")).to_have_text("第7章 交班记录")
    expect(next_page).to_be_disabled()
    open_chapter_steps(page)
    page.locator("#m-prev" if mobile else "#btn-prev").click()
    expect(page.locator("#paper h1")).to_have_text("第5章 交班记录")
    expect(page.locator("#m-info")).to_have_text("本地 2 / 3")
    assert {idx for idx, _ in reads} == {2, 5, 7}
    assert all(query.get("chapter_url") == [chapters[idx - 1]["url"]] for idx, query in reads)
    assert not any("retry" in path or "download" in path or "crawl" in path for path in writes)
    page.goto(base + full)
    expect(page.locator("#chap-list .chap-item")).to_have_count(8)
    page.locator('#chap-list [data-ch-idx="5"]').click()
    expect(page.locator("#paper h1")).to_have_text("第5章 交班记录")
    expect(page.locator("#chapter-list .ch")).to_have_count(8)


def test_missing_resume_preserves_history_and_later_selected_identity(partial_book):
    base, page, chapters, reads, writes = partial_book
    progress = base + "/api/books/field/progress"
    before = dict(idx=3, chapter_url=chapters[2]["url"], pct=56)
    assert page.request.post(progress, data=before).ok
    page.goto(base + "/reader/field?catalog=local")
    expect(page.locator("#paper")).to_contain_text("请从本地目录重新选择")
    assert not reads
    after = page.request.get(progress).json()
    assert (after["idx"], after["pct"]) == (3, 56)
    assert "/api/books/field/progress" not in writes
    page.locator('#chapter-list [data-ch-idx="5"]').click()
    expect(page.locator("#paper h1")).to_have_text("第5章 交班记录")
    # An old bookmark ordinal now belongs to a missing chapter. Identity still resolves to 7.
    page.goto(base + "/reader/field?" + urlencode(dict(catalog="local", ch=3, chapter_url=chapters[6]["url"])))
    expect(page.locator("#paper h1")).to_have_text("第7章 交班记录")
    assert {idx for idx, _ in reads} <= {2, 5, 7}


def test_missing_explicit_chapter_does_not_fall_back_to_history(partial_book):
    base, page, chapters, reads, _ = partial_book
    progress = base + "/api/books/field/progress"
    assert page.request.post(progress, data=dict(idx=2, pct=35, chapter_url=chapters[1]["url"])).ok
    page.goto(base + "/reader/field?catalog=local&ch=23")
    expect(page.locator("#paper")).to_contain_text("请重新选择")
    assert not reads
    assert page.request.get(progress).json()["pct"] == 35


def test_empty_local_book_never_requests_a_chapter(partial_book, tmp_path):
    base, page, _, reads, writes = partial_book
    write_book(tmp_path / "books", "empty", "潮汐年鉴", [("春季潮汐", None), ("秋季潮汐", None)])
    page.goto(base + "/reader/empty?catalog=local")
    expect(page.locator("#paper")).to_contain_text("本机没有可读章节")
    expect(page.locator("#chapter-list .ch")).to_have_count(0)
    expect(page.locator("#btn-next")).to_be_disabled()
    assert not reads
    assert not writes


@pytest.mark.parametrize("scope, count", [("local", 3), ("full", 8)])
def test_reader_bookmark_returns_to_its_own_edition(partial_book, scope, count):
    base, page, _, _, _ = partial_book
    page.set_viewport_size({"width": 320, "height": 740})
    page.goto(base + "/reader/field?ch=2&catalog=" + scope)
    expect(page.locator("#reader-book-name")).to_have_text("灯塔值班簿")
    reveal_reader_tools(page)
    parent = page.get_by_role("link", name="返回作品目录")
    expect(parent).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    parent.click()
    expect(page.locator("#chap-list .chap-item")).to_have_count(count)
    assert parse_qs(urlsplit(page.url).query)["key"] == ["field"]
