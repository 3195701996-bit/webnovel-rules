from urllib.parse import quote

from playwright.sync_api import expect
from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_reading_sync import API, TEXT, TITLE, enable, export, ok, save


def test_private_file_chooser_and_explicit_resume(libraries, reader_browser, tmp_path):
    client, use = libraries
    use("desktop")
    key = ok(
        client.post(
            "/api/books/import?filename=" + quote(TITLE) + ".txt", data=TEXT.encode()
        )
    )["key"]
    base, page = reader_browser
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="私人阅读备份").click()
    page.get_by_label("本机名称").fill("岸线电脑")
    page.get_by_role("button", name="启用私人备份").click()
    expect(page.get_by_role("status")).to_contain_text("已启用")
    expect(page.locator("#key")).to_be_visible()
    secret = page.locator("#key").input_value()
    page.locator("#reveal").click()
    save(client, "/api/books/" + key, 3, 93)
    with page.expect_download() as downloading:
        page.get_by_role("button", name="导出私人备份").click()
    here = tmp_path / "本机.wrreading"
    downloading.value.save_as(here)
    assert here.read_bytes().startswith(b"WR-PRIVATE-READING-1")
    second = client.application.test_client()
    use("independent")
    assert (
        ok(
            second.post(
                "/api/books/import?filename=" + quote(TITLE) + ".txt",
                data=TEXT.encode(),
            )
        )["key"]
        == key
    )
    enable(second, "岸线手机", secret)
    body = {"work": {"kind": "novel", "key": key}, "archive": here.read_text()}
    p = ok(second.post(API + "/preview", json=body))
    ok(
        second.post(
            API + "/apply",
            json=dict(body, revision=p["revision"], choices={"position": "file"}),
        )
    )
    save(second, "/api/books/" + key, 1, 8)
    other = tmp_path / "回读.wrreading"
    other.write_text(export(second, body["work"]))
    use("desktop")
    page.get_by_label("选择本人的备份文件").set_input_files(other)
    page.get_by_role("button", name="预览导入").click()
    expect(page.get_by_text("岸线手机 的备份：第1章 岸线 · 8%")).to_be_visible()
    assert ok(client.get("/api/books/" + key + "/progress"))["pct"] == 93
    page.get_by_label("处理方式").select_option("file")
    page.get_by_role("button", name="确认导入").click()
    expect(page.get_by_role("status")).to_contain_text("导入 1 条变更")
    assert ok(client.get("/api/books/" + key + "/progress"))["pct"] == 8
    page.get_by_role("button", name="预览导入").click()
    expect(page.locator("#counts")).to_contain_text("待选择 0 条")
    variant = ok(
        client.post(
            "/api/books/import?filename=个人修订版.txt",
            data=(TEXT + "\n追加一条复测记录。").encode(),
        )
    )["key"]
    page.reload()
    page.locator("#work").select_option(label="个人修订版 · 小说 / " + variant)
    page.locator("#archive").set_input_files(other)
    page.locator("#preview").click()
    expect(page.locator("#counts")).to_contain_text("文件版本不同")
    expect(page.locator("#apply")).to_be_hidden()
    page.get_by_label("本机目录中的第几章或话").fill("2")
    page.get_by_role("button", name="核对目标章节").click()
    expect(page.locator("#target")).to_contain_text("第2章")
    page.get_by_role("button", name="确认仅导入续读位置").click()
    expect(page.locator("#status")).to_have_text("已确认本机版本的续读位置")
    assert ok(client.get("/api/books/" + variant + "/progress"))["idx"] == 2
