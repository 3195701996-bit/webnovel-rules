from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from lxml.html import fromstring
import pytest
import requests

from server import assistant_mcp as mcp, assistant_scope
from test_book_transfer import libraries as libraries
from test_novel_annotations import put, select

DRIVER = Path(__file__).parent / "fixtures/assistant_client.cjs"


@contextmanager
def sdk():
    if not shutil.which("node") or subprocess.run(
            ["node", "-e", "require('@modelcontextprotocol/sdk/client/index.js')"],
            cwd=DRIVER.parent, capture_output=True).returncode:
        pytest.skip("通用客户端验收需要 Node 和 @modelcontextprotocol/sdk（见 docs/api/assistant-mcp.md）")
    with subprocess.Popen(["node", str(DRIVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        def command(op, **params):
            proc.stdin.write(json.dumps(dict(op=op, **params)) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())
        try:
            yield command
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)


@pytest.fixture
def owner(libraries):
    mcp.shutdown("test")
    client, use = libraries
    use("assistant")
    yield client
    mcp.shutdown("test")


def add(client, title, text):
    return client.post("/api/books/import", query_string={"filename": title + ".txt"},
                       data=("第1章 观测\n" + text).encode()).json["key"]


def mark(client, key, quote, note):
    path = "/api/books/" + key
    return put(client, path+"/annotations", dict(select(client, path, quote), note=note))


def connect_api(client, row, note=None):
    review = client.post("/settings/assistant/review", data={"edition": row.id})
    draft, = fromstring(review.get_data(as_text=True)).xpath('//input[@name="draft"]/@value')
    data = {"draft": draft, "minutes": 5}
    if note:
        data["note"] = "/".join([row.id, note["id"], note["revision"]])
    saved = client.post("/settings/assistant/connect", data=data)
    assert saved.status_code == 200
    cfg = json.loads(fromstring(saved.get_data(as_text=True)).get_element_by_id("config").text)["mcpServers"]["reader"]
    return {"url": cfg["url"], "authorization": cfg["headers"]["Authorization"]}


def test_browser_owner_and_standard_client_isolate_versions_and_note_revisions(owner, reader_browser, tmp_path):
    a = add(owner, "海岸记录", "第一种底本。向东观测。私人的测量。")
    b = add(owner, "海岸记录", "第二种底本。未授权的内页。")
    chosen = mark(owner, a, "向东观测", "分享的观测笔记")
    mark(owner, a, "私人的测量", "不分享的同书私人笔记")
    mark(owner, b, "未授权", "其他版本的私人笔记")
    rows = {b.directory.name: b for b in assistant_scope.library().values()}
    base, page = reader_browser
    page.set_viewport_size({"width": 390, "height": 850})
    page.goto(base+"/library?view=settings")
    page.get_by_role("link", name="个人助手授权").click()
    page.locator(f'input[value="{rows[a].id}"]').check()
    page.get_by_role("button", name="核对权限").click()
    page.get_by_role("checkbox", name="分享的观测笔记", exact=False).check()
    assert page.locator("input[name=note]:checked").input_value().endswith(chosen["revision"])
    page.get_by_role("button", name="允许一次客户端连接").click()
    cfg = json.loads(page.locator("#config").input_value())["mcpServers"]["reader"]
    params = dict(url=cfg["url"], authorization=cfg["headers"]["Authorization"])
    assert "不分享的同书私人笔记" not in page.locator("main").inner_text()
    page.goto(base+"/settings/assistant")
    assert page.locator("#config").count() == 0
    page.screenshot(path=tmp_path/"owner-scope.png")
    with sdk() as cmd:
        assert cmd("connect", **params)["value"]["name"] == "reader-library"
        assert cmd("list")["value"] == ["search_library", "read_notes"]
        with sdk() as another:
            assert another("connect", **params)["failed"]
        add(owner, "后来入库", "新作品。")
        mark(owner, a, "第一种", "授权以后新增的私人笔记")
        works = cmd("call", name="search_library", args={"query":"海岸"})["value"]
        assert works == [rows[a].metadata()]
        assert cmd("call", name="search_library", args={"query":"后来"})["value"] == []
        def notes(edition):
            return cmd("call", name="read_notes", args={"edition":edition})["value"]
        assert notes(rows[a].id) == [dict(edition=rows[a].id, chapter="第1章 观测", quote="向东观测", note="分享的观测笔记")]
        assert notes(rows[b].id) == notes("nonexistent") == []
        edit = owner.post("/api/books/"+a+"/annotations/"+chosen["id"],
                          json=dict(revision=chosen["revision"], color="green", note="修订后的私人笔记"))
        assert edit.status_code == 200
        assert notes(rows[a].id) == []
        page.get_by_role("button", name="撤销本次授权").click()
        page.get_by_role("button", name="核对权限").wait_for()
        assert cmd("call", name="search_library")["failed"]


@pytest.mark.parametrize("reverse_dns_available", [True, False])
def test_metadata_only_expiry_host_origin_and_shutdown(owner, monkeypatch, reverse_dns_available):
    if not reverse_dns_available:
        def no_reverse_lookup(*args, **kwargs):
            raise AssertionError("Local assistant must not need reverse DNS")
        monkeypatch.setattr("socket.getfqdn", no_reverse_lookup)
    key = add(owner, "潮汐", "局部采样。")
    mark(owner, key, "局部", "只给自己")
    row, = assistant_scope.library().values()
    cfg = connect_api(owner, row)
    http = requests.Session()
    http.trust_env = False
    assert http.post(cfg["url"], headers={"Origin":"https://unrelated.invalid"}, timeout=3).status_code == 403
    assert http.get(cfg["url"], headers={"Host":"other.invalid"}, timeout=3).status_code == 403
    assert http.get(cfg["url"], timeout=3).status_code == 401
    assert owner.get("/settings/assistant", environ_base={"REMOTE_ADDR":"192.0.2.66"}).status_code == 403
    assert owner.get("/settings/assistant", headers={"X-Forwarded-For":"192.0.2.66"}).status_code == 403
    with sdk() as cmd:
        assert cmd("connect", **cfg)["value"]
        assert cmd("list")["value"] == ["search_library"]
        assert cmd("call", name="read_notes", args={"edition":row.id})["failed"]
        mcp.active().deadline = time.monotonic() - 1
        assert cmd("call", name="search_library")["failed"]
    again = connect_api(owner, row)
    with sdk() as cmd:
        assert cmd("connect", **again)["value"]
        assert cmd("end")["value"]
        assert not mcp.active()
    last = connect_api(owner, row)
    with sdk() as cmd:
        assert cmd("connect", **last)["value"]
        mcp.shutdown("engine stop")
        assert cmd("list")["failed"]


def test_replaced_source_edition_loses_access(owner, libraries):
    from test_novel_annotations import book
    _, use = libraries
    root = use("other")/"books"
    root.mkdir(parents=True, exist_ok=True)
    base, directory, _, _ = book(root)
    row, = assistant_scope.library().values()
    cfg = connect_api(owner, row)
    with sdk() as cmd:
        assert cmd("connect", **cfg)["value"]
        assert cmd("call", name="search_library")["value"] == [row.metadata()]
        path = directory/"_state.json"
        record = json.loads(path.read_bytes())
        record["book"]["book_url"] = "urn:test:replacement"
        path.write_text(json.dumps(record))
        assert cmd("call", name="search_library")["value"] == []


def test_engine_process_exit_and_restart_require_fresh_grant(owner):
    key = add(owner, "返港", "合成观测数据。")
    directory = next(b.directory for b in assistant_scope.library().values() if b.directory.name == key)
    script = """
from pathlib import Path
import json, sys
from server import assistant_scope as scope, assistant_mcp as mcp, state
state.BOOKS_DIR = str(Path(sys.argv[1]).parent)
row, _ = scope.novel(Path(sys.argv[1]))
conn, token = mcp.open_connection((scope.Permission(row, ()),), 5)
print(json.dumps(dict(url=conn.url, authorization="Bearer "+token)), flush=True)
sys.stdin.read()
"""
    @contextmanager
    def engine():
        with subprocess.Popen([sys.executable, "-c", script, str(directory)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as process:
            try:
                yield process, json.loads(process.stdout.readline())
            finally:
                process.terminate()
                process.wait(timeout=5)

    with sdk() as cmd:
        with engine() as (_, old):
            assert cmd("connect", **old)["value"]
            assert cmd("call", name="search_library")["value"][0]["title"] == "返港"
        assert cmd("list")["failed"]
        with engine() as (_, fresh), sdk() as reconnect:
            assert reconnect("connect", url=fresh["url"], authorization=old["authorization"])["failed"]
            assert reconnect("connect", **fresh)["value"]


def test_imported_comic_metadata_only_and_invalid_note_pair(owner):
    from test_cbz_import import archive, png
    reply = owner.post("/api/manga/import?filename=浮标.cbz", data=archive([("1.png", png("navy"))]))
    assert reply.status_code == 201
    row, = assistant_scope.library().values()
    assert row.kind == "CBZ"
    page = owner.post("/settings/assistant/review", data={"edition":row.id})
    draft, = fromstring(page.get_data(as_text=True)).xpath('//input[@name="draft"]/@value')
    assert owner.post("/settings/assistant/connect", data=dict(draft=draft, minutes=5, note="other/note/rev")).status_code == 400
    assert not mcp.active()
    with sdk() as cmd:
        assert cmd("connect", **connect_api(owner, row))["value"]
        assert cmd("list")["value"] == ["search_library"]
        assert cmd("call", name="search_library")["value"] == [row.metadata()]


def test_revoke_during_read_and_restart_of_client(owner, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    add(owner, "样书", "仅在授权中可见。")
    row, = assistant_scope.library().values()
    cfg = connect_api(owner, row)
    with sdk() as first:
        assert first("connect", **cfg)["value"]
    with sdk() as reopened:
        assert reopened("connect", **cfg)["failed"]
    mcp.revoke(mcp.active().id)
    current = connect_api(owner, row)
    started, release = Event(), Event()
    original = assistant_scope.run_tool
    def pause(*args):
        result = original(*args)
        started.set()
        assert release.wait(7)
        return result
    monkeypatch.setattr(assistant_scope, "run_tool", pause)
    with sdk() as cmd, ThreadPoolExecutor(1) as pool:
        assert cmd("connect", **current)["value"]
        reply = pool.submit(cmd, "call", name="search_library")
        try:
            assert started.wait(5)
            assert owner.post("/settings/assistant/revoke", data={"connection":mcp.active().id}).status_code == 303
        finally:
            release.set()
        assert reply.result(timeout=5)["failed"]

def test_switch_of_library_root_does_not_follow_equal_content(owner, libraries):
    _, use = libraries
    key = add(owner, "本人的初始书库", "同一册作品。")
    row, = assistant_scope.library().values()
    with sdk() as client:
        assert client("connect", **connect_api(owner, row))["value"]
        use("separate-library")
        assert add(owner, "另一书库的标题", "同一册作品。") == key
        assert client("call", name="search_library")["value"] == []
