"""Publish through the Web settings and read with a separate HTTP client."""

from xml.etree import ElementTree as ET

import pytest
import requests
from test_short_chapters_web import write_book


@pytest.fixture
def publisher(tmp_path, monkeypatch, reader_browser, isolated_comic_library):
    from server import opds_publications, opds_publish, state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    books = tmp_path / "books"
    monkeypatch.setattr(state, "BOOKS_DIR", str(books))
    monkeypatch.setattr(opds_publish, "PAGE_SIZE", 2)
    for number in range(1, 5):
        write_book(books, f"sample-{number}", f"测绘日志 {number}", [("第一章 测点", f"经纬校准记录 {number}")])
    assert {row["title"] for row in opds_publications.candidates().values()} == {
        f"测绘日志 {number}" for number in range(1, 5)
    }
    base, page = reader_browser
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    yield base, page
    assert not errors


def open_settings(base, page):
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="发布 OPDS 书目").click()
    page.get_by_text("书目尚未启用", exact=True).wait_for()


def select(page, number):
    page.get_by_role("checkbox", name=f"测绘日志 {number}").check()


@pytest.mark.parametrize("width", [320, 1280])
def test_publish_download_rotate_revoke(publisher, width):
    base, page = publisher
    page.set_viewport_size({"width": width, "height": 780})
    open_settings(base, page)
    assert page.locator("#save").is_disabled()
    select(page, 1)
    page.get_by_role("button", name="下一页").click()
    select(page, 4)
    page.get_by_label("查找作品").fill("日志 1")
    page.get_by_role("button", name="查找", exact=True).click()
    page.get_by_role("checkbox", name="测绘日志 1").wait_for()
    assert page.get_by_role("checkbox", name="测绘日志 1").is_checked()
    assert page.locator("#pages").is_hidden()
    page.get_by_role("button", name="启用书目").click()
    page.get_by_text("新密码已生成，请保存到阅读器", exact=True).wait_for()
    feed = page.locator("#feed").input_value()
    assert feed == base + "/opds/library"
    user, password = page.locator("#username").inner_text(), page.locator("#password").input_value()
    assert user == "reader" and password
    assert page.locator("#password").get_attribute("type") == "password"
    page.get_by_role("button", name="显示密码").click()
    assert page.locator("#password").get_attribute("type") == "text"
    assert page.evaluate("""() => [...document.querySelectorAll('main *')]
        .filter(el => el.getClientRects().length).every(el =>
        el.getBoundingClientRect().left >= -1 && el.getBoundingClientRect().right <= innerWidth + 1)""")

    atom = {"a": "http://www.w3.org/2005/Atom"}
    with requests.Session() as reader:
        reader.trust_env = False
        assert reader.get(feed, timeout=5).status_code == 401
        reader.auth = (user, password)
        response = reader.get(feed, timeout=5)
        response.raise_for_status()
        entries = ET.fromstring(response.content).findall("a:entry", atom)
        assert {row.findtext("a:title", namespaces=atom) for row in entries} == {"测绘日志 1", "测绘日志 4"}
        for row in entries:
            number = row.findtext("a:title", namespaces=atom)[-1]
            link = row.find("a:link[@rel='http://opds-spec.org/acquisition']", atom)
            acquisition = requests.compat.urljoin(feed, link.attrib["href"])
            text = reader.get(acquisition, timeout=5)
            text.raise_for_status()
            assert "经纬校准记录 " + number in text.content.decode("utf-8-sig")

        page.reload()
        page.get_by_text("书目已启用", exact=True).wait_for()
        assert page.locator("#password").input_value() == ""
        assert page.locator("#new-password").is_hidden()
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="重新生成密码").click()
        page.get_by_text("新密码已生成，请保存到阅读器", exact=True).wait_for()
        assert reader.get(acquisition, timeout=5).status_code == 401
        reader.auth = (user, page.locator("#password").input_value())
        assert reader.get(acquisition, timeout=5).status_code == 200
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="停止发布").click()
        page.get_by_text("已停止发布", exact=True).wait_for()
        assert reader.get(feed, timeout=5).status_code == 404
        assert reader.get(acquisition, timeout=5).status_code == 404
        assert page.locator("#password").input_value() == ""


def test_conflict_requires_deliberate_scope_reload(publisher):
    base, page = publisher
    open_settings(base, page)
    select(page, 1)
    with page.context.browser.new_page() as other:
        open_settings(base, other)
        select(other, 2)
        other.locator("#save").click()
        other.get_by_text("新密码已生成，请保存到阅读器", exact=True).wait_for()
        page.locator("#save").click()
        page.get_by_text("书库或发布设置已更改。重新载入后，请核对共享范围。").wait_for()
        assert page.locator("#save").is_disabled()
        page.get_by_role("button", name="载入最新范围并放弃草稿").click()
        page.get_by_text("书目已启用", exact=True).wait_for()
        assert not page.get_by_role("checkbox", name="测绘日志 1").is_checked()
        assert page.get_by_role("checkbox", name="测绘日志 2").is_checked()
        assert page.locator("#new-password").is_hidden()


def test_read_failure_keeps_one_time_password_and_unsaved_draft(publisher):
    base, page = publisher
    open_settings(base, page)
    select(page, 1)
    failures = []

    def offline_read(route):
        if route.request.method == "GET":
            failures.append(route.request.url)
            route.abort()
        else:
            route.continue_()

    page.route("**/api/opds/publish*", offline_read)
    page.locator("#save").click()
    page.get_by_text("读取书目失败", exact=False).wait_for()
    password = page.locator("#password").input_value()
    assert password and failures
    assert page.locator("#save").is_disabled()
    page.unroute("**/api/opds/publish*", offline_read)
    page.locator("#reload").click()
    page.get_by_text("书目已启用", exact=True).wait_for()
    assert page.locator("#password").input_value() == password
    select(page, 2)
    page.route("**/api/opds/publish*", offline_read)
    page.locator("#next").click()
    page.get_by_text("读取书目失败", exact=False).wait_for()
    page.unroute("**/api/opds/publish*", offline_read)
    page.locator("#reload").click()
    page.get_by_text("已选 2 部 · 待保存", exact=True).wait_for()
    assert page.get_by_role("checkbox", name="测绘日志 2").is_checked()


def test_scope_can_remove_the_last_missing_edition(publisher, tmp_path):
    base, page = publisher
    open_settings(base, page)
    select(page, 1)
    page.locator("#save").click()
    page.get_by_text("新密码已生成，请保存到阅读器", exact=True).wait_for()
    (tmp_path / "books" / "sample-1" / "_state.json").unlink()
    page.reload()
    page.get_by_role("checkbox", name="已移出书库的版本").uncheck()
    page.locator("#save").click()
    page.get_by_text("共享范围已保存", exact=True).wait_for()
    assert page.get_by_role("checkbox", name="已移出书库的版本").count() == 0
    assert page.locator("#count").text_content() == "已选 0 部"


def test_prepare_scope_before_enabling_and_cancel_rotation(publisher):
    base, page = publisher
    open_settings(base, page)
    select(page, 1)
    page.get_by_role("button", name="仅保存选择").click()
    page.get_by_text("已保存选择，书目尚未启用", exact=True).wait_for()
    assert page.request.get(base + "/opds/library").status == 404
    page.reload()
    page.get_by_text("书目尚未启用", exact=True).wait_for()
    assert page.get_by_role("checkbox", name="测绘日志 1").is_checked()
    page.locator("#save").click()
    page.get_by_text("新密码已生成，请保存到阅读器", exact=True).wait_for()
    revision = page.request.get(base + "/api/opds/publish").json()["revision"]
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator("#rotate").click()
    assert page.request.get(base + "/api/opds/publish").json()["revision"] == revision


def test_pending_actions_reachable_on_long_touch_list(publisher, tmp_path, monkeypatch):
    from server import opds_publish

    base, page = publisher
    monkeypatch.setattr(opds_publish, "PAGE_SIZE", 40)
    for number in range(5, 42):
        write_book(tmp_path / "books", f"sample-{number}", f"测绘日志 {number}", [("第一章", "测绘")])
    page.set_viewport_size({"width": 360, "height": 740})
    open_settings(base, page)
    page.get_by_role("checkbox").first.check()
    assert page.locator("#save").evaluate("""btn => {
       const {left, top, width, height, bottom} = btn.getBoundingClientRect();
       return top >= 0 && bottom <= innerHeight && btn.contains(document.elementFromPoint(left+width/2, top+height/2));
    }""")
    page.get_by_role("checkbox").last.check()
    page.get_by_role("button", name="仅保存选择").click()
    page.get_by_text("已保存选择，书目尚未启用", exact=True).wait_for()
    assert page.locator("#count").text_content() == "已选 2 部"
