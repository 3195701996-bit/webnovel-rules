"""Build issues from local engineering bulletins using Chrome and the production RSS routes."""
from contextlib import contextmanager
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

LAB = "材料试验室"
PUMP = "泵组工程组"
BULLETINS = {
    LAB: ("materials", [
        ("热处理复测", "2026-11-04T00:00:00Z"),
        ("载荷试验", "2026-11-04T07:59:59+08:00"),
        ("温度计核对", "2026-11-03T22:00:00Z"),
        ("取样记录", "2026-11-02T01:00:00+01:00"),
        ("批次复验", "2026-11-01T23:59:59Z"),
        ("留样规程", ""),
        ("证书索引", "2026-11-03T23:59:59Z"),
    ]),
    PUMP: ("pumps", [
        ("巡检交接", "2026-11-03T09:00:00Z"),
        ("对中测量", "2026-11-02T08:00:00Z"),
        ("压力复核", "2026-11-02T06:00:00Z"),
        ("保养规程", ""),
    ]),
}
PREVIEW = "/api/rss/issue/preview"
EXPORT = "/api/rss/issue.epub"
TITLE = "工程交班 & 校准"


def feed_url(source):
    return "https://bulletins.example/" + BULLETINS[source][0] + ".atom"


def atom(source, url):
    slug, records = BULLETINS.get(source, ("archive", []))
    entries = []
    for index, (heading, published) in enumerate(records):
        content = "" if heading == "证书索引" else f"<content>技术记录：{heading}。</content>"
        entries.append(f"""<entry><id>urn:{slug}:{index}</id><title>{heading}</title>
          <author><name>值班工程师</name></author><link href="{url}/{index}"/>
          <published>{published}</published>{content}</entry>""")
    return (f'<feed xmlns="http://www.w3.org/2005/Atom"><title>{source}</title>'
            + "".join(entries) + "</feed>").encode()


@pytest.fixture
def newsroom(reader_browser, monkeypatch, tmp_path):
    from engine import rss
    from server import state

    base, page = reader_browser
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    upstream, unexpected, errors = [], [], []
    sources = {feed_url(source): source for source in BULLETINS}

    @contextmanager
    def resource(url, limit, seconds):
        upstream.append(url)
        yield url, "application/atom+xml", BytesIO(atom(sources[url], url))

    monkeypatch.setattr(rss, "resource", resource)
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def console(msg):
        if msg.type not in ("error", "warning"):
            return
        # Error cases below check the actual response code and its rendered recovery.
        if urlsplit(msg.location["url"]).path in (PREVIEW, EXPORT) and "Failed to load resource" in msg.text:
            return
        errors.append(msg.text)

    def observe(req):
        if not req.url.startswith(base + "/") or (req.method != "GET" and
                (req.method, urlsplit(req.url).path) != ("POST", "/api/rss")):
            unexpected.append((req.method, req.url))

    page.on("console", console)
    page.on("request", observe)
    page.goto(base + "/rss")
    expect(page.get_by_role("link", name="制作离线期刊")).to_have_count(0)
    for url, source in sources.items():
        page.get_by_label("RSS / Atom 地址").fill(url)
        page.get_by_role("button", name="添加订阅").click()
        expect(page.get_by_role("link", name=source)).to_be_visible()
    feeds = page.request.get(base + "/api/rss").json()["feeds"]
    ids = {f["title"]: f["id"] for f in feeds}
    mark(page, base, ids[LAB], "温度计核对")
    yield base, page, ids, sources
    assert sorted(upstream) == sorted(sources)
    assert not unexpected
    assert not errors


def mark(page, base, fid, title):
    entries = f"{base}/api/rss/{fid}/entries"
    records = page.request.get(entries).json()["items"]
    eid = next(row["id"] for row in records if row["title"] == title)
    assert page.request.post(f"{entries}/{eid}/read", data={"read": True}).ok


def open_editor(page):
    page.get_by_role("link", name="制作离线期刊").click()
    expect(page.get_by_role("heading", name="制作离线期刊")).to_be_focused()
    expect(page).to_have_title("制作离线期刊 · RSS / Atom 订阅")
    expect(page.get_by_label("RSS / Atom 地址")).to_have_count(0)


def choose(page, source):
    page.get_by_role("checkbox", name=source, exact=False).check()


def preview(page):
    with page.expect_response(lambda res: urlsplit(res.url).path == PREVIEW) as pending:
        page.get_by_role("button", name="预览期刊").click()
    assert pending.value.ok
    expect(page.locator(".issue-result")).to_be_visible()
    return parse_qs(urlsplit(pending.value.url).query), pending.value.json()


def save(page, tmp_path):
    with page.expect_download() as saving:
        page.get_by_role("button", name="下载 EPUB").click()
    download = saving.value
    assert download.failure() is None and download.suggested_filename.endswith(".epub")
    assert urlsplit(download.url).path == EXPORT
    path = tmp_path / "issue.epub"
    download.save_as(path)
    return path, parse_qs(urlsplit(download.url).query)


def verify_epub(path, title, ordered, groups):
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        assert archive.read("mimetype") == b"application/epub+zip"
        container = ET.fromstring(archive.read("META-INF/container.xml"))
        opf_path = PurePosixPath(container.find(".//{*}rootfile").attrib["full-path"])
        opf = ET.fromstring(archive.read(str(opf_path)))
        assert opf.findtext(".//{*}metadata/{*}title") == title
        manifest = opf.findall(".//{*}manifest/{*}item")
        hrefs = {item.get("id"): item.get("href") for item in manifest}
        spine = [hrefs[item.attrib["idref"]] for item in opf.findall(".//{*}spine/{*}itemref")]
        assert len(spine) == len(set(spine)) == len(ordered)
        nav_href = next(item.attrib["href"] for item in manifest if "nav" in item.get("properties", "").split())
        nav = ET.fromstring(archive.read(str(opf_path.parent / nav_href))).find(".//{*}nav")
        assert [a.get("href") for a in nav.findall(".//{*}a")] == spine
        assert [a.text for a in nav.findall(".//{*}a")] == [heading for _, heading in ordered]
        group_rows = [li for li in nav.findall("{*}ol/{*}li") if li.find("{*}ol") is not None]
        assert [(li.findtext("{*}span"), len(li.findall("{*}ol/{*}li"))) for li in group_rows] == groups
        for href, (source, heading) in zip(spine, ordered):
            body = ET.fromstring(archive.read(str(opf_path.parent / href))).find("{*}body")
            assert body.findtext("{*}h1") == heading
            text = "".join(body.itertext())
            assert source in text and "值班工程师" in text and f"技术记录：{heading}。" in text
            index = next(i for i, row in enumerate(BULLETINS[source][1]) if row[0] == heading)
            assert body.find(".//{*}a").get("href") == f"{feed_url(source)}/{index}"


@pytest.mark.parametrize("order", ["feed", "oldest", "newest"])
def test_issue_saved_matches_reviewed_rules_and_sample(newsroom, tmp_path, order):
    base, page, ids, _ = newsroom
    mobile = order == "oldest"
    if mobile:
        page.set_viewport_size({"width": 320, "height": 640})
    open_editor(page)
    requested = [LAB] if mobile else [LAB, PUMP]
    for source in requested:
        choose(page, source)
    page.get_by_label("期刊名称").fill("  " + TITLE + "  ")
    page.get_by_label("编排顺序").select_option(order)
    form_rules = {"feed": [ids[s] for s in requested], "order": [order], "title": [TITLE]}
    if order == "feed":
        page.get_by_label("起始日期").fill("2026-11-02")
        page.get_by_label("截止日期").fill("2026-11-03")
        page.get_by_label("仅收录未读文章").check()
        ordered = [(LAB, "载荷试验"), (LAB, "取样记录"), (PUMP, "巡检交接"), (PUMP, "对中测量")]
        form_rules.update(since=["2026-11-02"], until=["2026-11-03"], unread=["1"], per_feed=["2"])
    elif mobile:
        page.get_by_label("截止日期").fill("2026-11-03")
        ordered = [(LAB, "温度计核对"), (LAB, "载荷试验")]
        form_rules.update(until=["2026-11-03"], unread=["0"], per_feed=["2"])
    else:
        ordered = [(LAB, "热处理复测"), (LAB, "载荷试验"), (LAB, "温度计核对"), (PUMP, "巡检交接"),
                   (PUMP, "对中测量"), (PUMP, "压力复核"), (LAB, "取样记录"), (LAB, "批次复验"),
                   (LAB, "留样规程"), (PUMP, "保养规程")]
        form_rules.update(unread=["0"], per_feed=["20"])
    if order != "newest":
        page.get_by_label("每个源最多收录的最新文章数").fill("2")
    query, result = preview(page)
    assert query == form_rules
    expect(page.locator(".issue-result h2")).to_have_text(TITLE)
    expect(page.locator(".issue-result p")).to_have_text(f"共收录 {len(ordered)} 篇")
    expect(page.locator(".issue-result ul li")).to_have_text(
        [f"{s} · {sum(group == s for group, _ in ordered)} 篇" for s in requested]
    )
    sample = page.locator(".issue-sample ol li")
    expect(sample).to_have_text([f"{heading} · {source}" for source, heading in ordered[:5]])
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(page.get_by_role("button", name="下载 EPUB")).to_be_in_viewport()
    expect(sample.first).to_be_in_viewport()
    page.screenshot(path=tmp_path / ("mobile-preview.png" if mobile else "desktop-preview.png"))
    path, saved = save(page, tmp_path)
    assert saved == {**query, "revision": [result["revision"]]}
    verify_epub(path, TITLE, ordered, [(LAB, 2), (PUMP, 2)] if order == "feed" else [])
    expect(page).to_have_url(base + "/rss?issue=1")
    if mobile:
        page.go_back()
    else:
        page.get_by_role("link", name="我的订阅", exact=False).click()
    expect(page.get_by_role("link", name="制作离线期刊")).to_be_focused()
    expect(page.get_by_label("期刊名称")).to_have_count(0)
    expect(page.get_by_text("6 篇未读 · 共 7 篇")).to_be_visible()
    expect(page.get_by_text("4 篇未读 · 共 4 篇")).to_be_visible()


def test_empty_and_invalid_rules_are_recoverable(newsroom):
    _, page, _, _ = newsroom
    open_editor(page)
    title = page.get_by_label("期刊名称")
    per_feed = page.get_by_label("每个源最多收录的最新文章数")
    check = page.get_by_role("button", name="预览期刊")
    download = page.get_by_role("button", name="下载 EPUB")
    sent = []
    page.on("request", lambda req: sent.append(req.url) if urlsplit(req.url).path in (PREVIEW, EXPORT) else None)
    check.click()
    expect(page.locator('.issue-feeds input').first).to_be_focused()
    choose(page, LAB)
    for invalid in ("   ", "材" * 101):
        title.fill(invalid)
        check.click()
        expect(title).to_be_focused()
    title.fill("钢" * 99 + "🧪")
    for invalid in ("0", "101", "1.5", ""):
        per_feed.fill(invalid)
        check.click()
        expect(per_feed).to_be_focused()
    per_feed.fill("100")
    page.get_by_label("起始日期").fill("2027-01-01")
    until = page.get_by_label("截止日期")
    until.fill("2026-12-31")
    check.click()
    expect(until).to_be_focused()
    expect(download).to_be_disabled()
    assert not sent
    until.fill("")
    query, result = preview(page)
    assert query["since"] == ["2027-01-01"] and "until" not in query
    assert result["total"] == 0
    expect(download).to_be_disabled()
    expect(page.get_by_role("status")).to_contain_text("没有符合条件的离线正文")
    page.get_by_label("起始日期").fill("")
    preview(page)
    expect(download).to_be_enabled()
    title.fill("工程质量周刊")
    expect(page.locator(".issue-result")).to_be_hidden()
    expect(download).to_be_disabled()
    assert len(sent) == 2


@pytest.mark.parametrize("code", [404, 409, 422])
def test_export_failure_keeps_rules_and_recovers(newsroom, monkeypatch, tmp_path, code):
    from server import rss_issue

    base, page, ids, _ = newsroom
    open_editor(page)
    choose(page, LAB)
    choose(page, PUMP)
    page.get_by_label("期刊名称").fill(TITLE)
    page.get_by_label("仅收录未读文章").check()
    _, earlier = preview(page)
    if code == 404:
        assert page.request.delete(f"{base}/api/rss/{ids[PUMP]}").ok
    elif code == 409:
        mark(page, base, ids[LAB], "载荷试验")
    else:
        monkeypatch.setattr(rss_issue, "MAX_ISSUE_BYTES", 64)
    downloads = []
    page.on("download", lambda file: downloads.append(file))
    download = page.get_by_role("button", name="下载 EPUB")
    with page.expect_response(lambda res: urlsplit(res.url).path == EXPORT) as rejected:
        download.click()
    assert rejected.value.status == code
    expect(page.get_by_role("status")).to_contain_text(f"HTTP {code}")
    expect(download).to_be_disabled()
    expect(page.locator(".issue-result")).to_be_hidden()
    expect(page.get_by_label("期刊名称")).to_have_value(TITLE)
    assert not downloads
    if code == 404:
        page.get_by_role("button", name="重新读取订阅列表").click()
        expect(page.get_by_role("checkbox", name=PUMP, exact=False)).to_have_count(0)
        expect(page.get_by_role("checkbox", name=LAB, exact=False)).to_be_checked()
    elif code == 422:
        # Emulate a device with just enough capacity for a single article.
        monkeypatch.setattr(rss_issue, "MAX_ISSUE_BYTES", 1024)
        page.get_by_role("checkbox", name=PUMP, exact=False).uncheck()
        page.get_by_label("每个源最多收录的最新文章数").fill("1")
    _, updated = preview(page)
    assert updated["total"] < earlier["total"] and updated["revision"] != earlier["revision"]
    _, final = save(page, tmp_path)
    assert final["revision"] == [updated["revision"]]
    assert len(downloads) == 1


def test_preview_failure_retry_without_sample_and_late_response(newsroom):
    base, page, _, _ = newsroom
    open_editor(page)
    choose(page, LAB)
    check = page.get_by_role("button", name="预览期刊")
    download = page.get_by_role("button", name="下载 EPUB")
    held = []

    def delay(route):
        # Obtain the real response first so late delivery and replacement are deterministic.
        held.append((route, route.fetch()))

    route_pattern = "**/api/rss/issue/preview?*"
    page.route(route_pattern, delay)
    with page.expect_request(lambda req: urlsplit(req.url).path == PREVIEW):
        check.click()
    expect(check).to_be_disabled()
    page.get_by_label("编排顺序").select_option("oldest")
    expect(check).to_be_enabled()
    held[0][0].fulfill(response=held[0][1])
    expect(download).to_be_disabled()
    expect(page.locator(".issue-result")).to_be_hidden()
    page.unroute(route_pattern, delay)
    page.route(route_pattern, lambda route: route.fulfill(status=400, json={"error": "期刊名称无效"}), times=1)
    check.click()
    expect(page.get_by_role("status")).to_contain_text("HTTP 400")
    expect(download).to_be_disabled()

    def older_response(route):
        data = route.fetch().json()
        data.pop("sample", None)
        route.fulfill(json=data)

    page.route(route_pattern, older_response, times=1)
    preview(page)
    expect(page.locator(".issue-sample")).to_be_hidden()
    expect(download).to_be_enabled()
    held.clear()
    page.route(route_pattern, delay)
    with page.expect_request(lambda req: urlsplit(req.url).path == PREVIEW):
        check.click()
    page.get_by_role("link", name="我的订阅", exact=False).click()
    expect(page.get_by_role("link", name="制作离线期刊")).to_be_focused()
    held[0][0].fulfill(response=held[0][1])
    expect(page).to_have_url(base + "/rss")
    expect(page.get_by_role("status")).to_be_empty()
    expect(download).to_have_count(0)


def test_selection_order_limit_keyboard_and_back_on_narrow_screen(newsroom):
    base, page, ids, sources = newsroom
    page.set_viewport_size({"width": 320, "height": 568})
    for n in range(31):
        url = f"https://bulletins.example/archive-{n}.atom"
        source = f"测绘记录 {n:02d}"
        sources[url] = source
        added = page.request.post(base + "/api/rss", data={"url": url})
        assert added.ok
        ids[source] = added.json()["feed"]["id"]
    page.reload()
    launcher = page.get_by_role("link", name="制作离线期刊")
    expect(launcher).to_be_visible()
    launcher.focus()
    page.evaluate("scrollTo({top:125, behavior:'instant'})")
    before = page.evaluate("scrollY")
    assert before > 0
    launcher.press("Enter")
    expect(page.get_by_role("heading", name="制作离线期刊")).to_be_focused()
    checkboxes = page.locator(".issue-feeds input")
    expect(checkboxes).to_have_count(33)
    names = [LAB, PUMP] + [f"测绘记录 {n:02d}" for n in range(30)]
    for source in names:
        choose(page, source)
    extra = page.get_by_role("checkbox", name="测绘记录 30", exact=False)
    extra.focus()
    extra.press("Space")
    expect(extra).not_to_be_checked()
    expect(page.get_by_role("status")).to_contain_text("最多可选 32 个")
    page.get_by_role("checkbox", name=LAB, exact=False).uncheck()
    choose(page, LAB)
    query, _ = preview(page)
    assert query["feed"] == [ids[s] for s in names[1:] + [LAB]]
    expect(page.locator(".issue-result details")).not_to_have_attribute("open", "")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.go_back()
    expect(launcher).to_be_focused()
    assert abs(page.evaluate("scrollY") - before) <= 2


def test_edit_while_archive_is_preparing_cancels_old_download(newsroom, tmp_path):
    from threading import Event

    from flask import request, request_started

    from app import app

    base, page, ids, _ = newsroom
    open_editor(page)
    choose(page, LAB)
    _, first = preview(page)
    downloads = []
    page.on("download", lambda file: downloads.append(file))
    started, release = Event(), Event()

    def hold_export(sender, **kwargs):
        if request.path == EXPORT:
            started.set()
            release.wait(8)

    download = page.get_by_role("button", name="下载 EPUB")
    page.expose_function("issueExportStarted", started.is_set)
    with request_started.connected_to(hold_export, app):
        try:
            download.click()
            page.wait_for_function("() => window.issueExportStarted()")
            expect(download).to_be_disabled()
            with page.expect_event("requestfailed", predicate=lambda req: urlsplit(req.url).path == EXPORT):
                page.get_by_label("期刊名称").fill(TITLE)
        finally:
            release.set()
    expect(page.locator(".issue-result")).to_be_hidden()
    expect(download).to_be_disabled()
    assert not downloads
    _, updated = preview(page)
    assert updated["revision"] != first["revision"]
    # Activity in an unselected source must not prevent saving the reviewed issue.
    mark(page, base, ids[PUMP], "巡检交接")
    _, query = save(page, tmp_path)
    assert len(downloads) == 1 and query["revision"] == [updated["revision"]]
