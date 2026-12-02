"""Source identity, missing evidence and concurrent edits during a bounded review."""

import pytest

from engine.app_utils import cache_key_of, file_fingerprint
from engine.recent_chapters import ReviewUnavailable, review


class Publisher:
    toc_truncated = False

    def __init__(self, rows):
        self.rows = rows
        self.content = "修订后的原文"
        self.reads = []

    def get_book(self, url, **kwargs):
        return url

    def get_toc(self, book, **kwargs):
        return self.rows

    def get_content(self, url, **kwargs):
        self.reads.append(url)
        return self.content


def fixture(folder, urls):
    entries = [dict(url=url, name=f"章节 {i}") for i, url in enumerate(urls)]
    catalog = folder / "_state.json"
    catalog.write_text("{}")
    cache = folder / (cache_key_of(urls[0]) + ".cache")
    cache.write_text("章节 0\n本地原文")
    state = dict(book=dict(book_url="https://harbor.example"), chapters=entries)
    publisher = Publisher(list(entries))
    stamp = file_fingerprint(catalog.stat())
    return publisher, cache, lambda: review(folder, state, publisher, 3, stamp)


def test_only_successful_observations_advance_revision(tmp_path):
    publisher, cache, check = fixture(tmp_path, ["harbor/40"])
    assert check()["revised"] == 1
    publisher.content = ""
    assert check()["unavailable"] == 1
    publisher.content = "修订后的原文"
    assert check()["revised"] == 0
    publisher.content += "再次修订"
    assert check()["revised"] == 1
    assert cache.read_text().endswith("本地原文")


def test_cache_key_collision_and_partial_catalog(tmp_path):
    publisher, _, check = fixture(tmp_path, ["harbor/a.b"])
    publisher.rows = [dict(url="harbor/a_b", name="同名异章")]
    result = check()
    assert (result["unavailable"], result["added"]) == (2, 0)
    publisher.toc_truncated = True
    with pytest.raises(ReviewUnavailable, match="目录不完整"):
        check()
    assert publisher.reads == []


def test_concurrent_cache_replacement_is_retryable(tmp_path, monkeypatch):
    publisher, cache, check = fixture(tmp_path, ["harbor/40"])
    def replace(url, **kwargs):
        cache.write_text("另一份本地修订")
        return "远端修订"
    with monkeypatch.context() as m:
        m.setattr(publisher, "get_content", replace)
        with pytest.raises(ReviewUnavailable, match="已变化"):
            check()
    assert not (tmp_path / "_recent_chapter_checks.json").exists()
    assert cache.read_text() == "另一份本地修订"
    assert check()["revised"] == 1


def test_many_new_urls_do_not_displace_recent_local_work(tmp_path):
    publisher, _, check = fixture(tmp_path, ["harbor/40"])
    publisher.rows += [dict(name=f"章{n}", url=f"harbor/{n}") for n in range(41, 50)]
    result = check()
    assert (result["revised"], result["added"]) == (1, 3)
    assert publisher.reads == ["harbor/40"]
    assert [row["name"] for row in result["items"]] == ["章节 0", "章47", "章48", "章49"]
