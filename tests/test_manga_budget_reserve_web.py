from hashlib import sha256

import test_manga_budget_reserve as sample
from manga_detail_web_actions import open_manga_tools
from playwright.sync_api import expect
from test_manga_budget_reserve import SOURCE, WORK, cid

book = sample.book
survey = sample.survey
plates = sample.plates


def test_browser_budget_and_disconnected_local_pages(plates, reader_browser):
    p = plates
    base, page = reader_browser
    sizes = [len(b) for b in p.bodies]
    occupied = 2 * sum(sizes) - sizes[1]
    page.goto(f"{base}/manga_detail?source={SOURCE}&id={WORK}")
    open_manga_tools(page)
    expect(page.locator("#offline-reserve-status")).to_contain_text("接下来的两整话")
    page.get_by_text("按字节预算备读", exact=True).click()
    panel = page.locator("#reserve-budget")
    first = panel.get_by_label("起始目录序号")
    expect(first).to_have_value("1")
    first.fill("20")
    panel.get_by_label("结束目录序号").fill("22")
    cap = panel.get_by_label("备读上限（字节）")
    floor = panel.get_by_label("磁盘保留量（字节）")
    status = panel.get_by_role("status")
    start = panel.get_by_role("button", name="按此预算开始")

    def check(limit, reserve):
        cap.fill(str(limit))
        floor.fill(str(reserve))
        expect(start).to_be_disabled()
        panel.get_by_role("button", name="核对范围与空间").click()
        expect(start).to_be_enabled()

    check(3 * sum(sizes) + 1, 2**53 - 1)
    expect(status).to_contain_text("连续可读 1 话")
    expect(status).to_contain_text("已知待取约 6,256 字节")
    expect(status).to_contain_text("1 话页数待查")
    start.click()
    expect(status).to_contain_text("已达磁盘保留量", timeout=20000)
    assert p.hits == []
    check(occupied + sizes[1] + 777, 0)
    start.click()
    expect(status).to_contain_text("已达所选范围的字节预算", timeout=20000)
    expect(status).to_contain_text("连续可读 2 话")
    assert p.hits == [(cid(21), 1), (cid(22), 0)]
    check(sum(sizes) * 3 + 1, 0)
    start.click()
    expect(status).to_contain_text("备读完成", timeout=20000)
    expect(status).to_contain_text("连续可读 3 话")
    assert p.summary()["occupied_bytes"] == sum(sizes) * 3
    before = list(p.hits)
    p.online[0] = False
    # Keep the local Flask reader accessible but block all non-local browser traffic.
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
    for n in (20, 21, 22):
        page.goto(f"{base}/manga_reader?source={SOURCE}&cid={WORK}&chapter_id={cid(n)}&catalog=local")
        page.wait_for_function("window._curImgs?.length === 3")
        for i, expected in enumerate(p.bodies):
            page.evaluate("n => seekReaderProgress(n)", i + 1)
            page.wait_for_function(
                """i => [...document.querySelectorAll('#stage img')].some(
                img => img.complete && img.naturalWidth && img.src.includes('/img/'+i+'?'))""",
                arg=i,
            )
            actual = page.evaluate(
                """async i => {
                const image = [...document.querySelectorAll('#stage img')].find(el => el.src.includes('/img/'+i+'?'));
                await image.decode();
                const data = await (await fetch(image.src)).arrayBuffer();
                return [...new Uint8Array(await crypto.subtle.digest('SHA-256',data))].map(b=>b.toString(16).padStart(2,'0')).join('');
            }""",
                i,
            )
            assert actual == sha256(expected).hexdigest()
    assert p.hits == before
