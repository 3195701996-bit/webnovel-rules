"""Only synthetic books and a loopback SMTP receiver. Assert the received MIME and spine."""
import io
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from lxml import html
from playwright.sync_api import expect

from engine import task_mail
from novel_detail_web_actions import open_novel_tools
from test_book_transfer import libraries as libraries
from test_manga_metadata_cbz_web import DETAIL, EPISODE, downloaded as downloaded, open_export
from test_task_mail_web import inbox as inbox, wait_for


@pytest.fixture
def shelf(libraries, inbox):
    client, use = libraries
    root = use("reading")
    key = client.post("/api/books/import?filename=海岸测量.txt",
                      data="第1章 灯塔\n海潮已过石阶。\n第2章 港口\n小船回到港湾。".encode()).json["key"]
    task_mail.configure(root, dict(enabled=True, host="127.0.0.1", port=inbox.server_address[1],
        security="loopback", sender="sender@fixture.invalid", recipient="alerts@fixture.invalid"))
    return client, root, key


def form(client, url, action):
    doc = html.fromstring(client.get(url).get_data(as_text=True))
    fields = doc.xpath('//input[@name="action" and @value=$action]', action=action)
    assert len(fields) == 1, doc.text_content()
    return {node.get("name"): node.get("value", "") for node in fields[0].getparent().xpath(".//input[@name]")}


def set_address(client, url, address):
    assert client.post(url, data={**form(client, url, "address"), "address": address}).status_code == 303


def attachment(path):
    message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    assert str(message["To"]) == "device@fixture.invalid"
    assert str(message["From"]) == "sender@fixture.invalid"
    assert str(message["Message-ID"]).endswith("@reader-mail.local>")
    parts = list(message.iter_attachments())
    assert len(parts) == 1 and parts[0].get_filename().startswith("海岸测量")
    return parts[0]


def test_export_to_reader_from_chrome(shelf, inbox, reader_browser, tmp_path):
    client, root, key = shelf
    public_before = task_mail.view(root)[0]
    base, page = reader_browser
    page.set_viewport_size({"width": 390, "height": 820})
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="阅读器邮箱").click()
    page.get_by_label("接收阅读副本的邮箱").fill("device@fixture.invalid")
    page.get_by_role("button", name="保存阅读器邮箱").click()
    expect(page.get_by_label("接收阅读副本的邮箱")).to_have_value("device@fixture.invalid")
    assert task_mail.view(root)[0] == public_before
    page.goto(base + "/novel_detail?key=" + key)
    open_novel_tools(page)
    page.get_by_role("button", name="导出电子书").click()
    dialog = page.get_by_role("dialog", name="导出电子书")
    dialog.get_by_role("combobox").select_option("epub")
    dialog.get_by_role("button", name="发送到阅读器").click()
    expect(page.get_by_role("heading", name="海岸测量")).to_be_visible()
    expect(page.locator("main")).to_contain_text("EPUB 阅读副本 · 2 章")
    assert not inbox.messages
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path / "confirm.png")
    url = urlsplit(page.url)
    path = url.path + "?" + url.query
    duplicate = form(client, path, "send")
    inbox.hold = True
    # Leave the relay's DATA reply pending while the other client submits the same confirmation.
    def concurrent_submit():
        try:
            wait_for(lambda: inbox.messages)
            return client.application.test_client().post(path, data=duplicate).status_code
        finally:
            inbox.release.set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        second = pool.submit(concurrent_submit)
        page.get_by_role("button", name="确认发送这份副本").click()
        assert second.result() == 303
    expect(page.get_by_role("status")).to_have_text("SMTP 已接收该副本。", timeout=20000)
    page.reload()
    expect(page.get_by_role("button", name="确认发送这份副本")).to_have_count(0)
    assert len(inbox.messages) == 1
    part = attachment(inbox.messages[0])
    assert part.get_content_type() == "application/epub+zip"
    with ZipFile(io.BytesIO(part.get_payload(decode=True))) as z:
        assert z.testzip() is None and z.read("mimetype") == b"application/epub+zip"
        opf = next(n for n in z.namelist() if n.endswith(".opf"))
        package = ET.fromstring(z.read(opf))
        names = {item.get("id"): item.get("href") for item in package.findall(".//{*}manifest/{*}item")}
        spine = [names[r.get("idref")] for r in package.findall(".//{*}spine/{*}itemref")]
        contents = "".join(z.read(opf.rpartition("/")[0] + "/" + n).decode() for n in spine)
        assert contents.index("海潮已过石阶。") < contents.index("小船回到港湾。")


def test_recipient_revision_rejection_and_retry(shelf, inbox):
    client, root, key = shelf
    url = "/reader-mail/" + key + "?format=txt"
    set_address(client, url, "old@fixture.invalid")
    stale = form(client, url, "send")
    set_address(client, url, "device@fixture.invalid")
    assert client.post(url, data=stale).status_code == 409
    current = form(client, url, "send")
    cache = next((root / "books" / key).glob("*.cache"))
    cache.write_text("本地正文发生变化。")
    assert client.post(url, data=current).status_code == 409
    assert not inbox.messages
    inbox.reject = True
    confirm = form(client, url, "send")
    assert client.post(url, data=confirm, follow_redirects=True).status_code == 200
    retry = form(client, url, "send")
    assert retry["confirm"] != confirm["confirm"]
    inbox.reject = False
    assert client.post(url, data=confirm).status_code == 409
    assert client.post(url, data=retry).status_code == 303
    part = attachment(inbox.messages[0])
    assert part.get_content_type() == "text/plain" and "本地正文发生变化。" in part.get_content()
    assert client.post(url, data=retry).status_code == 303 and len(inbox.messages) == 1
    assert client.get(url, environ_base={"REMOTE_ADDR": "192.0.2.8"}).status_code == 403


def test_settings_do_not_reveal_or_move_shared_password(shelf):
    client, root, _ = shelf
    task_mail.configure(root, dict(enabled=True, host="mail.example.invalid", port=465, security="tls",
        username="fixture", password="secret-fixture", sender="sender@fixture.invalid", recipient="alerts@fixture.invalid"))
    url = "/settings/reader-mail"
    assert b"secret-fixture" not in client.get(url).data
    update = dict(form(client, url, "transport"), host="new.example.invalid", port=465, security="tls",
                  username="fixture", password="", sender="sender@fixture.invalid")
    assert client.post(url, data=update).status_code == 400
    assert client.post(url, data={**update, "host": "mail.example.invalid"}).status_code == 303
    with task_mail.database(root) as db:
        cfg = task_mail.config(db)
        assert cfg["password"] == "secret-fixture" and cfg["recipient"] == "alerts@fixture.invalid" and cfg["enabled"]


def test_unacknowledged_data_is_never_automatically_resent(shelf, inbox):
    client, _, key = shelf
    url = "/reader-mail/" + key
    set_address(client, url, "device@fixture.invalid")
    confirmed = form(client, url, "send")
    inbox.hold = True
    try:
        result = client.post(url, data=confirmed, follow_redirects=True)
        assert "回执未确认" in result.get_data(as_text=True)
    finally:
        inbox.release.set()
    assert client.post(url, data=confirmed).status_code == 303
    assert len(inbox.messages) == 1


def test_comic_scope_and_real_cbz(reader_browser, downloaded, isolated_comic_library, inbox, monkeypatch, tmp_path):
    from server import state
    client, _ = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path / "config"))
    task_mail.configure(state.DATA_DIR, dict(enabled=True, host="127.0.0.1", port=inbox.server_address[1],
        security="loopback", sender="sender@fixture.invalid", recipient="alerts@fixture.invalid"))
    set_address(client, "/settings/reader-mail", "device@fixture.invalid")
    base, page = reader_browser
    page.goto(base + DETAIL)
    dialog = open_export(page)
    dialog.locator("[name=scope]").select_option(EPISODE)
    dialog.get_by_role("button", name="发送到阅读器").click()
    expect(page.locator("main")).to_contain_text("CBZ 阅读副本 · 1 页")
    expect(page.get_by_role("heading", level=2)).to_contain_text("第7话")
    assert not inbox.messages
    page.get_by_role("button", name="确认发送这份副本").click()
    expect(page.get_by_role("status")).to_have_text("SMTP 已接收该副本。")
    msg = BytesParser(policy=policy.default).parsebytes(inbox.messages[0].read_bytes())
    part, = msg.iter_attachments()
    assert part.get_content_type() == "application/vnd.comicbook+zip"
    with ZipFile(io.BytesIO(part.get_payload(decode=True))) as cbz:
        assert cbz.testzip() is None
        assert [cbz.read(n) for n in cbz.namelist() if n.endswith(".png")] == downloaded[EPISODE]


def test_manual_mail_uses_disabled_notification_transport_without_resubscribing(shelf, inbox):
    client, root, key = shelf
    task_mail.configure(root, {"enabled": False})
    url = "/reader-mail/" + key
    assert client.head(url).status_code == 200
    set_address(client, url, "device@fixture.invalid")
    confirmed = form(client, url, "send")
    foreign = client.post(url, data=confirmed, environ_base={"REMOTE_ADDR": "192.0.2.8"})
    assert foreign.status_code == 403 and not inbox.messages
    assert client.post(url, data=confirmed).status_code == 303
    cfg, notices = task_mail.view(root)
    assert not cfg["enabled"] and cfg["recipient"] == "alerts@fixture.invalid" and not notices
    set_address(client, url, "device@FIXTURE.INVALID")
    assert client.post(url, data=confirmed).status_code == 303 and len(inbox.messages) == 1
    response = client.get(url)
    assert response.cache_control.no_store and "SMTP 已接收该副本" in response.get_data(as_text=True)
