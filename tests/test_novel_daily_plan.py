"""HTTP contract for daily portions of a locally authored field surveying manual."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from io import BytesIO
from threading import Barrier
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from PIL import Image

from engine.app_utils import cache_key_of

DAY = "2024-02-28"
LEAP_DAY = "2024-02-29"
AFTER_GAP = "2024-03-07"
FILENAME = "survey-private-draft-317.epub"
AUTHOR = "测量员甲的内部署名"
NOTE = "合成书签私注：下班前复核仪器箱"
TITLES = ("导线外业", "高程复核", "成果交接")
FIGURE = "〔插图 1〕"
SHORT = ("整平仪器并复核基座" * 12)[:86] + "。"
CHECK = ("记录测站𠮷的仪器高" * 13)[:96] + "。"
SENTENCE = ("测站𠮷 A组读数复核" * 12)[:98] + "。"
RUN = SENTENCE * 110
# Ordinals here correspond to visible_lines, including the real illustration slot.
LINES = (
    (SHORT, CHECK, RUN, FIGURE, RUN, "〔插图 2〕", "归档外业手簿。"),
    ("往返高差闭合后，核对水准点编号。", "按路线长度分配改正数。"),
    ("项目负责人签收断面图。",),
)
ANCHOR_FIELDS = {"url", "title", "index", "revision", "paragraph", "start", "quote", "before", "after"}


@pytest.fixture(scope="module")
def epub():
    names = ("traverse", "levels", "handover")
    manifest = "".join(f'<item id="{n}" href="{n}.xhtml" media-type="application/xhtml+xml"/>'
                       for n in reversed(names))
    spine = "".join(f'<itemref idref="{n}"/>' for n in names)
    links = "".join(f'<li><a href="{n}.xhtml">{t}</a></li>' for n, t in zip(names, TITLES))
    prefix = '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
    png = BytesIO()
    Image.new("RGB", (8, 8), "gray").save(png, format="PNG")
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=ZIP_STORED)
        archive.writestr("META-INF/container.xml", """
            <container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
            <rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/>
            </rootfiles></container>""")
        archive.writestr("book.opf", f"""
            <package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
            <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
            <dc:identifier id="id">urn:survey:daily-plan</dc:identifier>
            <dc:title>工程测量作业手册</dc:title><dc:creator>{AUTHOR}</dc:creator><dc:language>zh</dc:language>
            <meta property="dcterms:modified">2024-02-01T00:00:00Z</meta></metadata><manifest>{manifest}
            <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
            <item id="plate" href="plate.png" media-type="image/png"/></manifest><spine>{spine}</spine>
            </package>""")
        archive.writestr("plate.png", png.getvalue())
        archive.writestr("nav.xhtml", prefix + '<head><title>目录</title></head><body>'
                         f'<nav epub:type="toc"><ol>{links}</ol></nav></body></html>')
        for name, title, lines in zip(names, TITLES, LINES):
            body = "".join('<img src="plate.png" alt="仪器基座示意"/>' if line == FIGURE
                           else f"<p>{line}</p>" for line in lines)
            archive.writestr(name + ".xhtml", prefix + f"<head><title>{title}</title></head>"
                             f"<body><h1>{title}</h1>{body}</body></html>")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, state

    for module in (novel_api, state):
        monkeypatch.setattr(module, "DATA_DIR", str(tmp_path))
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    return app.test_client()


def imported(client, filename, raw):
    response = client.post("/api/books/import", query_string={"filename": filename}, data=raw)
    assert response.status_code == 201, response.get_json()
    return "/api/books/" + response.json["key"]


@pytest.fixture
def book(client, epub):
    return imported(client, FILENAME, epub)


def ok(response):
    assert response.status_code in (200, 201), (response.status_code, response.get_json(silent=True))
    assert response.is_json
    return response.json


def get_plan(client, book, day=DAY):
    return client.get(book + "/daily-plan", query_string={"day": day})


def post_plan(client, book, action, revision="", day=DAY, **extra):
    return client.post(book + "/daily-plan", json=dict(action=action, revision=revision, day=day, **extra))


def private_fields_absent(data):
    text = json.dumps(data, ensure_ascii=False)
    for private in (FILENAME, AUTHOR, NOTE, "Traceback", ".sqlite3", "_state.json", ".cache",
                    "/Users/", "/private/var/", "/tmp/"):
        assert private not in text


def summary(response):
    data = ok(response)
    assert len(response.data) <= 8192
    private_fields_absent(data)
    assert set(data) == {"eligible", "plan"} and data["eligible"] is True
    plan = data["plan"]
    assert set(plan) == {"status", "revision", "completed", "total", "target_chars", "ready_on",
                         "available", "portion"}
    assert isinstance(plan["revision"], str) and plan["revision"]
    assert type(plan["available"]) is bool
    assert date.fromisoformat(plan["ready_on"]).isoformat() == plan["ready_on"]
    assert all(type(plan[k]) is int for k in ("completed", "total", "target_chars"))
    assert 0 <= plan["completed"] <= plan["total"] and 100 <= plan["target_chars"] <= 20000
    if plan["status"] == "done":
        assert plan["completed"] == plan["total"] and not plan["available"] and plan["portion"] is None
    else:
        assert plan["status"] in ("active", "paused")
        portion = plan["portion"]
        assert set(portion) == {"number", "chars", "start", "end"}
        assert type(portion["number"]) is int and portion["number"] == plan["completed"] + 1 <= plan["total"]
        assert type(portion["chars"]) is int and 1 <= portion["chars"] <= plan["target_chars"]
        for anchor in (portion["start"], portion["end"]):
            assert set(anchor) == ANCHOR_FIELDS
            assert all(type(anchor[k]) is int for k in ("index", "paragraph", "start"))
    return plan


def create(client, book, target=1500):
    plan = summary(post_plan(client, book, "create", target_chars=target))
    assert (plan["completed"], plan["status"], plan["available"], plan["ready_on"], plan["target_chars"]) == (
        0, "active", True, DAY, target)
    return plan


def error(response, statuses=(409,), *, code=None):
    assert response.status_code in statuses, (response.status_code, response.get_json(silent=True))
    assert response.is_json and len(response.data) <= 4096
    data = response.json
    assert isinstance(data["error"], str) and 1 < len(data["error"].strip()) <= 512
    private_fields_absent(data)
    if code:
        assert data["code"] == code
    return data


def resolve(client, book, anchor):
    return ok(client.post(book + "/locations/resolve", json={"anchor": anchor, "read": True}))


def absolute_position(client, book, anchor):
    """Verify against the ordinary reader and the independent, authored paragraph sequence."""
    idx, p, at = (anchor[k] for k in ("index", "paragraph", "start"))
    assert 1 <= idx <= len(LINES) and 0 <= p < len(LINES[idx - 1])
    line = LINES[idx - 1][p]
    assert line != FIGURE and 0 <= at < len(line)
    assert anchor["quote"] and line.startswith(anchor["quote"], at)
    result = resolve(client, book, anchor)
    assert result["count"] == 1 and result["items"] == [anchor]
    chapter = ok(client.get(f"{book}/chapter/{idx}"))
    for field in ("content", "url", "revision", "name", "index", "skip_title"):
        assert result["chapter"][field] == chapter[field]
    assert (chapter["url"], chapter["revision"], chapter["name"], chapter["index"]) == (
        anchor["url"], anchor["revision"], anchor["title"], idx)
    before = [s for lines in LINES[:idx - 1] for s in lines] + list(LINES[idx - 1][:p])
    return sum(len(s) for s in before if s != FIGURE) + at


def reader_records(client, book):
    return tuple(ok(client.get(book + path)) for path in ("/progress", "/bookmarks"))


def original_bytes(client, book):
    with client.get(book + "/original") as response:
        assert response.status_code == 200 and response.mimetype == "application/epub+zip"
        return response.data


def test_imported_manual_and_real_reader_oracle(client, book, epub):
    assert original_bytes(client, book) == epub
    toc = ok(client.get(book))["chapters"]
    assert [c["name"] for c in toc] == list(TITLES)
    assert sum(map(len, LINES[0])) - len(FIGURE) > 20000
    for idx, (title, lines) in enumerate(zip(TITLES, LINES), 1):
        ch = ok(client.get(f"{book}/chapter/{idx}"))
        assert ch["skip_title"] and ch["content"].splitlines() == [title, *lines]
        assert set(ch["images"]) == ({FIGURE} if idx == 1 else set())
    matches = ok(client.get(book + "/text-search", query_string={"q": "𠮷 A组"}))["items"]
    assert len(matches) > 1
    assert absolute_position(client, book, matches[1]) > absolute_position(client, book, matches[0])


def test_every_portion_resolves_and_preserves_original_and_reader_records(client, book, epub):
    toc = ok(client.get(book))["chapters"]
    export_revision = ok(client.get(book + "/epub/preview"))["revision"]
    with client.get(book + "/epub", query_string={"revision": export_revision}) as response:
        assert response.status_code == 200
        with ZipFile(BytesIO(response.data)) as archive:
            original_nav = archive.read("EPUB/nav.xhtml")
    links = ElementTree.fromstring(original_nav).findall(".//{*}nav//{*}a")
    assert len(links) == len(TITLES) and all(a.text.endswith(title) for a, title in zip(links, TITLES))
    other = toc[-1]
    assert ok(client.post(book + "/progress", json={"idx": other["index"], "pct": 73,
                                                    "chapter_url": other["url"]}))["ok"]
    mark, = ok(client.get(book + "/text-search", query_string={"q": "签收断面图"}))["items"]
    assert ok(client.post(book + "/bookmarks", json={"anchor": mark}))["ok"]
    saved, = ok(client.get(book + "/bookmarks"))["items"]
    assert ok(client.post(book + "/bookmarks/" + saved["id"], json={"note": NOTE}))["ok"]
    records = reader_records(client, book)
    assert records[0]["pct"] == 73 and records[1]["items"][0]["note"] == NOTE
    assert ok(get_plan(client, book)) == {"eligible": True, "plan": None}
    plan = create(client, book)
    total = plan["total"]
    day = date.fromisoformat(DAY)
    seen = 0
    for number in range(1, total + 1):
        portion = plan["portion"]
        assert plan["available"] and plan["total"] == total and portion["number"] == number
        assert absolute_position(client, book, portion["start"]) == seen
        seen += portion["chars"]
        assert absolute_position(client, book, portion["end"]) == seen - 1
        # A new reader session loading both endpoints must not advance the plan.
        fresh = client.application.test_client()
        assert summary(get_plan(fresh, book, day.isoformat())) == plan
        updated = summary(post_plan(client, book, "complete", plan["revision"], day.isoformat()))
        assert updated["revision"] != plan["revision"] and updated["completed"] == number
        day += timedelta(days=1)
        if number < total:
            assert updated["status"] == "active" and not updated["available"] and updated["ready_on"] == day.isoformat()
            plan = summary(get_plan(client, book, day.isoformat()))
            assert plan == dict(updated, available=True)
        else:
            assert updated["status"] == "done" and summary(get_plan(client, book, day.isoformat())) == updated
            error(post_plan(client, book, "complete", updated["revision"], day.isoformat()), code="conflict")
    assert seen == sum(len(s) for lines in LINES for s in lines if s != FIGURE)
    assert ok(client.get(book))["chapters"] == toc
    assert reader_records(client, book) == records and original_bytes(client, book) == epub
    with client.get(book + "/epub", query_string={"revision": export_revision}) as response:
        assert response.status_code == 200 and response.mimetype == "application/epub+zip"
        with ZipFile(BytesIO(response.data)) as archive:
            assert archive.read("EPUB/nav.xhtml") == original_nav
            for name in archive.namelist():
                data = archive.read(name)
                assert NOTE.encode() not in data and updated["revision"].encode() not in data
            for idx, title in enumerate(TITLES, 1):
                assert title.encode() in archive.read(f"EPUB/chapter-{idx}.xhtml")


def test_short_paragraphs_and_long_repeated_sentences(client, book):
    plan = create(client, book, target=100)
    day = date.fromisoformat(DAY)
    for p, expected in enumerate((SHORT, CHECK, SENTENCE)):
        portion = plan["portion"]
        assert plan["available"] and portion["chars"] == len(expected)
        for side, offset in (("start", 0), ("end", len(expected) - 1)):
            anchor = portion[side]
            assert (anchor["index"], anchor["paragraph"], anchor["start"]) == (1, p, offset)
            absolute_position(client, book, anchor)
        if p < 2:
            summary(post_plan(client, book, "complete", plan["revision"], day.isoformat()))
            day += timedelta(days=1)
            plan = summary(get_plan(client, book, day.isoformat()))


def test_pause_resume_missed_days_and_locked_reread(client, book):
    first = create(client, book)
    locked = summary(post_plan(client, book, "complete", first["revision"]))
    assert not locked["available"] and locked["ready_on"] == LEAP_DAY
    assert locked["completed"] == 1 and locked["portion"]["number"] == 2
    paused = summary(post_plan(client, book, "pause", locked["revision"]))
    assert paused == dict(locked, status="paused", revision=paused["revision"])
    assert paused["revision"] != locked["revision"]
    assert summary(get_plan(client, book, AFTER_GAP)) == paused
    error(post_plan(client, book, "complete", paused["revision"], AFTER_GAP), code="conflict")
    for anchor in (first["portion"]["start"], paused["portion"]["end"]):
        absolute_position(client, book, anchor)
    resumed = summary(post_plan(client, book, "resume", paused["revision"], AFTER_GAP))
    assert resumed == dict(locked, revision=resumed["revision"], available=True)
    assert resumed["revision"] != paused["revision"]
    assert summary(get_plan(client, book, DAY)) == dict(resumed, available=False)
    error(post_plan(client, book, "complete", resumed["revision"], DAY), code="conflict")
    after = summary(post_plan(client, book, "complete", resumed["revision"], AFTER_GAP))
    assert after["completed"] == 2 and after["ready_on"] == "2024-03-08" and not after["available"]
    error(post_plan(client, book, "complete", after["revision"], AFTER_GAP), code="conflict")
    assert summary(get_plan(client, book, AFTER_GAP)) == after


def race(client, book, action, revision, **extra):
    gate = Barrier(4)

    def submit(_):
        with client.application.test_client() as peer:
            gate.wait(timeout=10)
            return post_plan(peer, book, action, revision, **extra)

    with ThreadPoolExecutor(max_workers=gate.parties) as pool:
        replies = list(pool.map(submit, range(gate.parties)))
    statuses = [r.status_code for r in replies]
    assert statuses.count(409) == gate.parties - 1, statuses
    winner, = [summary(r) for r in replies if r.status_code != 409]
    for reply in replies:
        if reply.status_code == 409:
            error(reply, code="conflict")
    assert summary(get_plan(client, book)) == winner
    return winner


def test_concurrent_create_complete_and_replay(client, book):
    first = race(client, book, "create", "", target_chars=1500)
    assert first["completed"] == 0
    second = race(client, book, "complete", first["revision"])
    assert second["completed"] == 1 and second["revision"] != first["revision"]
    error(post_plan(client, book, "complete", first["revision"], AFTER_GAP), code="conflict")
    assert summary(get_plan(client, book, AFTER_GAP)) == dict(second, available=True)


def test_terminal_completion_uses_supplied_day(client, book):
    plan = create(client, book, target=20000)
    day = date.fromisoformat(DAY)
    for _ in range(plan["total"] - 1):
        plan = summary(post_plan(client, book, "complete", plan["revision"], day.isoformat()))
        day += timedelta(days=1)
    day += timedelta(days=7)
    done = summary(post_plan(client, book, "complete", plan["revision"], day.isoformat()))
    tomorrow = (day + timedelta(days=1)).isoformat()
    assert done["status"] == "done" and done["ready_on"] == tomorrow
    assert summary(get_plan(client, book, tomorrow)) == done


def cache_path(client, book, tmp_path, idx):
    url = ok(client.get(f"{book}/chapter/{idx}"))["url"]
    return tmp_path / "books" / book.rsplit("/", 1)[1] / (cache_key_of(url) + ".cache")


def changed(response, revision):
    data = error(response, code="edition_changed")
    assert data["revision"] == revision


def test_stale_text_with_ambiguous_matches_requires_explicit_atomic_replan(client, book, tmp_path):
    plan = create(client, book)
    locked = summary(post_plan(client, book, "complete", plan["revision"]))
    anchor = locked["portion"]["start"]
    path = cache_path(client, book, tmp_path, 1)
    # Remove the original paragraph. Several remaining spans have identical surrounding text.
    old = path.read_text(encoding="utf-8")
    path.write_text(old.replace(RUN, "复测记录待校核。", 1), encoding="utf-8")
    alternatives = resolve(client, book, anchor)
    assert alternatives["count"] > 1 and "chapter" not in alternatives
    rev = locked["revision"]
    changed(get_plan(client, book, AFTER_GAP), rev)
    changed(post_plan(client, book, "complete", rev, AFTER_GAP), rev)
    error(post_plan(client, book, "create", "", target_chars=100), code="conflict")
    error(post_plan(client, book, "create", rev, target_chars=99), (400, 422))
    changed(get_plan(client, book), rev)
    replacement = race(client, book, "create", rev, target_chars=100)
    assert (replacement["target_chars"], replacement["completed"], replacement["status"]) == (100, 0, "active")
    assert replacement["revision"] != rev
    for side in ("start", "end"):
        a = replacement["portion"][side]
        result = resolve(client, book, a)
        assert result["items"] == [a] and result["chapter"]["revision"] == a["revision"] != anchor["revision"]


def test_complete_checks_next_portion_before_advancing(client, book, tmp_path):
    plan = create(client, book, target=20000)
    assert plan["portion"]["end"]["index"] == 1
    # The second installment includes the middle chapter between its endpoint chapters.
    path = cache_path(client, book, tmp_path, 2)
    raw = path.read_bytes()
    edited = raw.replace("往返".encode(), "双程".encode())
    assert edited != raw and len(edited) == len(raw)
    path.write_bytes(edited)
    changed(post_plan(client, book, "complete", plan["revision"]), plan["revision"])
    path.write_bytes(raw)
    assert summary(get_plan(client, book)) == plan
    path.write_bytes(edited)
    changed(post_plan(client, book, "complete", plan["revision"]), plan["revision"])
    rebuilt = summary(post_plan(client, book, "create", plan["revision"], target_chars=1500))
    assert rebuilt["completed"] == 0 and rebuilt["revision"] != plan["revision"] and rebuilt["target_chars"] == 1500


def test_removed_original_excerpt_never_advances(client, book, tmp_path):
    plan = create(client, book)
    anchor = plan["portion"]["start"]
    path = cache_path(client, book, tmp_path, 1)
    original = path.read_bytes()
    path.write_text(TITLES[0] + "\n外业数据移至新版附表。", encoding="utf-8")
    error(client.post(book + "/locations/resolve", json={"anchor": anchor, "read": True}))
    changed(get_plan(client, book), plan["revision"])
    changed(post_plan(client, book, "complete", plan["revision"]), plan["revision"])
    path.write_bytes(original)
    assert summary(get_plan(client, book)) == plan


def test_changed_spine_requires_replan_even_when_excerpt_still_resolves(client, book, tmp_path):
    plan = create(client, book)
    old = plan["portion"]["start"]
    path = tmp_path / "books" / book.rsplit("/", 1)[1] / "_state.json"
    catalog = json.loads(path.read_bytes())
    catalog["chapters"].reverse()
    path.write_text(json.dumps(catalog), encoding="utf-8")
    ordinary = resolve(client, book, old)
    assert ordinary["items"] == [dict(old, index=len(TITLES))]
    changed(get_plan(client, book), plan["revision"])
    changed(post_plan(client, book, "complete", plan["revision"]), plan["revision"])
    new = summary(post_plan(client, book, "create", plan["revision"], target_chars=1500))
    start = new["portion"]["start"]
    assert new["completed"] == 0 and new["revision"] != plan["revision"]
    assert (start["index"], start["title"], start["paragraph"], start["start"]) == (1, TITLES[-1], 0, 0)
    assert resolve(client, book, start)["items"] == [start]


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_failed_rebuild_keeps_working_copy(client, book, tmp_path, damage):
    plan = create(client, book)
    current = cache_path(client, book, tmp_path, 1)
    later = cache_path(client, book, tmp_path, 3)
    before, tail = current.read_bytes(), later.read_bytes()
    current.write_bytes(before + "\n校订仪器高。".encode())
    changed(get_plan(client, book), plan["revision"])
    if damage == "missing":
        later.unlink()
    else:
        later.write_bytes(tail + b"\xff")
    rejected = error(post_plan(client, book, "create", plan["revision"], target_chars=100), (400, 404, 409, 422))
    assert str(tmp_path) not in json.dumps(rejected, ensure_ascii=False)
    current.write_bytes(before)
    later.write_bytes(tail)
    assert summary(get_plan(client, book)) == plan


def test_missing_chapter_cannot_publish_partial_plan(client, book, tmp_path):
    path = cache_path(client, book, tmp_path, 3)
    original = path.read_bytes()
    path.unlink()
    error(post_plan(client, book, "create", target_chars=1500), (400, 404, 409, 422))
    path.write_bytes(original)
    assert ok(get_plan(client, book)) == {"eligible": True, "plan": None}
    assert create(client, book)["completed"] == 0


def test_healthy_plan_cannot_be_replaced_even_with_current_revision(client, book):
    plan = create(client, book)
    working = summary(post_plan(client, book, "complete", plan["revision"]))
    reply = post_plan(client, book, "create", working["revision"], target_chars=100)
    after = summary(get_plan(client, book))
    assert (reply.status_code, after["completed"], after["target_chars"]) == (409, 1, 1500)
    error(reply, code="conflict")
    assert after == working


def test_only_imported_epub_is_eligible(client, book):
    plain = imported(client, "外业复核.txt", CHECK.encode())
    assert ok(get_plan(client, plain)) == {"eligible": False, "plan": None}
    error(post_plan(client, plain, "create", target_chars=1500), (400, 409, 422))
    error(get_plan(client, "/api/books/missing-survey"), (404,))
    assert ok(get_plan(client, book)) == {"eligible": True, "plan": None}


def test_plan_and_revision_are_private_to_one_import(client, book, epub):
    copy = BytesIO(epub)
    with ZipFile(copy, "a") as archive:
        archive.comment = "测量手册校订版".encode()
    other = imported(client, "测量手册校订版.epub", copy.getvalue())
    assert other != book
    first = create(client, book)
    assert ok(get_plan(client, other)) == {"eligible": True, "plan": None}
    error(post_plan(client, other, "create", first["revision"], target_chars=100), code="conflict")
    second = create(client, other, target=100)
    error(post_plan(client, other, "complete", first["revision"]), code="conflict")
    assert summary(get_plan(client, book)) == first and summary(get_plan(client, other)) == second


def test_book_with_local_chapters_but_no_epub_import_is_ineligible(client, book, tmp_path):
    path = tmp_path / "books" / book.rsplit("/", 1)[1] / "_state.json"
    catalog = json.loads(path.read_bytes())
    del catalog["local_import"]
    path.write_text(json.dumps(catalog), encoding="utf-8")
    assert ok(client.get(book))["local_import"] is False
    assert ok(get_plan(client, book)) == {"eligible": False, "plan": None}
    error(post_plan(client, book, "create", target_chars=1500), (400, 409, 422))
    assert ok(client.get(book + "/chapter/1"))["downloaded"]


def test_unreadable_plan_store_is_preserved(client, book, tmp_path):
    from engine.novel_daily_plan import DATABASE

    plan = create(client, book)
    store = tmp_path / "books" / book.rsplit("/", 1)[1] / DATABASE
    original = store.read_bytes()
    damaged = (NOTE + "（合成损坏记录）").encode()
    store.write_bytes(damaged)
    for reply in (get_plan(client, book), post_plan(client, book, "complete", plan["revision"]),
                  post_plan(client, book, "create", plan["revision"], target_chars=100)):
        msg = error(reply, (409, 422, 503))
        assert str(tmp_path) not in json.dumps(msg, ensure_ascii=False)
    assert store.read_bytes() == damaged
    store.write_bytes(original)
    assert summary(get_plan(client, book)) == plan


@pytest.mark.parametrize("changes", [
    {"day": None}, {"day": "2023-02-29"}, {"day": "2024-2-28"}, {"day": "2024-02-28T23:59:59Z"},
    {"action": "advance"}, {"revision": None}, {"target_chars": None}, {"target_chars": True},
    {"target_chars": "1500"}, {"target_chars": 1500.5}, {"target_chars": 99}, {"target_chars": 20001},
], ids=["missing-day", "impossible-day", "unpadded-day", "timestamp", "unknown-action", "missing-revision",
        "missing-target", "boolean", "string", "float", "below-min", "above-max"])
def test_invalid_create_leaves_empty_plan(client, book, changes):
    command = {"action": "create", "day": DAY, "revision": "", "target_chars": 1500}
    command.update(changes)
    command = {k: v for k, v in command.items() if v is not None}
    error(client.post(book + "/daily-plan", json=command), (400, 422))
    assert ok(get_plan(client, book)) == {"eligible": True, "plan": None}


def test_malformed_requests_leave_existing_plan_unchanged(client, book, tmp_path):
    plan = create(client, book)
    url = book + "/daily-plan"
    error(get_plan(client, book, "2024-02-30"), (400, 422))
    for raw in (b"[]", b'{"action":'):
        error(client.post(url, data=raw, content_type="application/json"), (400, 422))
    large = post_plan(client, book, "complete", plan["revision"], NOTE * 2000)
    msg = error(large, (400, 413, 422))
    assert str(tmp_path) not in json.dumps(msg, ensure_ascii=False)
    assert summary(get_plan(client, book)) == plan
