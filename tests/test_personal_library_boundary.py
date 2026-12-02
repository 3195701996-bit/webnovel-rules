"""Upgrades close old sharing routes and keep separate personal libraries independent."""
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import sys
from contextlib import contextmanager
import os

import pytest
import requests


@contextmanager
def instance(root, password=""):
    root.mkdir(exist_ok=True)
    env = dict(os.environ, WR_DATA_DIR=str(root), WR_AUTH_PASSWORD=password, WR_PROFILE="desktop",
               WR_DISABLE_BACKGROUND="1", WR_DEFER_INIT="1")
    env.pop("WR_SOURCES_DIR", None)
    run = """
from app import app, _auth_load
from werkzeug.serving import make_server
_auth_load()
http = make_server('127.0.0.1', 0, app)
print('PORT=' + str(http.server_port), flush=True)
http.serve_forever()
"""
    with subprocess.Popen([sys.executable, "-u", "-c", run], env=env, text=True,
                          cwd=Path(__file__).resolve().parents[1], stdout=subprocess.PIPE) as proc:
        try:
            for line in proc.stdout:
                if line.startswith("PORT="):
                    break
            else:
                pytest.fail("private library did not start")
            yield f"http://127.0.0.1:{int(line[5:])}"
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def test_two_instances_old_links_and_owner_recovery(tmp_path):
    pw = secrets.token_urlsafe(24)
    with instance(tmp_path / "a", pw) as a, instance(tmp_path / "b", pw) as b:
        owner, guest, other = (requests.Session() for _ in range(3))
        for session in (owner, guest, other):
            session.trust_env = False
        assert owner.post(a + "/login", data={"password": pw}, allow_redirects=False, timeout=5).is_redirect
        assert other.post(b + "/login", data={"password": pw}, allow_redirects=False, timeout=5).is_redirect
        # Each instance starts with shipped sources and persists its own edits.
        sources_a, sources_b = [tmp_path / name / "sources" for name in ("a", "b")]
        for session, base in ((owner, a), (other, b)):
            assert session.get(base + "/api/sources", timeout=5).ok
        assert (sources_a / "zh.wikisource.org.json").is_file()
        local_rule = dict(uid="private-rule", bookSourceName="私人的规则", bookSourceUrl="https://one.example")
        (sources_a / "private-rule.json").write_text(json.dumps(local_rule))
        assert "private-rule" in owner.get(a + "/api/sources", timeout=5).text
        assert "private-rule" not in other.get(b + "/api/sources", timeout=5).text
        assert not (sources_b / "private-rule.json").exists()
        result = owner.post(a + "/api/books/import", params={"filename": "私人的随笔.txt"},
                            data="第一章\n只有我保存的段落。".encode(), timeout=5)
        assert result.status_code == 201, result.text
        book = "/api/books/" + result.json()["key"]
        assert owner.get(a + book, timeout=5).ok
        # Even HTTP clients that replay the cookie to another port cannot open that library.
        assert owner.get(b + book, timeout=5).status_code == 401
        assert other.get(b + book, timeout=5).status_code == 404
        legacy = tmp_path / "a" / "borrow_sessions"
        legacy.mkdir()
        token = secrets.token_urlsafe(32)
        old = legacy / (hashlib.sha256(token.encode()).hexdigest() + ".json")
        data = json.dumps({"works": [{"key": result.json()["key"], "title": "私人的随笔"}]}).encode()
        old.write_bytes(data)
        guest.cookies.set("wr_borrow", token, domain="127.0.0.1", path="/")
        assert guest.get(a + book, timeout=5).status_code == 403
        assert guest.get(a + "/borrow/book/1", allow_redirects=False, timeout=5).headers["Location"] == "/login"
        assert guest.post(a + "/login", data={"password": "wrong"}, timeout=5).status_code == 401
        assert guest.get(a + book, timeout=5).status_code == 403
        assert guest.post(a + "/login", data={"password": pw}, allow_redirects=False, timeout=5).is_redirect
        assert guest.get(a + book, timeout=5).status_code == 200
        assert old.read_bytes() == data
        for path in ("/borrow/setup", "/borrow/book/1", "/opds/publish", "/opds/library",
                     "/opds/library/" + "0" * 64 + ".txt", "/books/example/buddy-notes"):
            response = owner.get(a + path, timeout=5)
            assert response.status_code == 404 and "私人的随笔" not in response.text
        for path in ("/api/opds/publish", book + "/buddy-notes/import", "/borrow/setup",
                     "/borrow/end", "/api/reading-thoughts"):
            assert owner.post(a + path, json={}, timeout=5).status_code == 404
        for path in ("/library?view=settings", "/novel_detail?key=" + result.json()["key"],
                     "/reader/" + result.json()["key"]):
            response = owner.get(a + path, timeout=5)
            assert response.ok and 'buddy-notes' not in response.text and '/borrow/' not in response.text
            assert '/opds/publish' not in response.text
        assert owner.get(a + "/api/opds/catalogs", timeout=5).ok
        # First upgrade invalidates the old password-only cookie.
        obsolete = requests.Session()
        obsolete.cookies.set("wr_auth", hashlib.sha256(("wr" + pw).encode()).hexdigest())
        assert obsolete.get(a + book, timeout=5).status_code == 401
    with instance(tmp_path / "a", pw) as reopened:
        assert owner.get(reopened + book, timeout=5).status_code == 200


def test_remote_readers_and_forwarders_need_owner_password(monkeypatch):
    import app
    monkeypatch.setattr(app, "_auth_enabled", False)
    monkeypatch.setattr(app, "_is_mobile", lambda: False)
    client = app.app.test_client()
    url = "/api/opds/catalogs"
    assert client.get(url).status_code == 200
    assert client.get(url, environ_base={"REMOTE_ADDR": "192.0.2.22"}).status_code == 403
    assert client.get(url, headers={"X-Forwarded-For": "192.0.2.22"}).status_code == 403
    client.set_cookie("wr_borrow", "old")
    assert client.get(url).status_code == 403


def test_seed_copy_excludes_private_and_edited_rules_and_preserves_removals(tmp_path):
    from engine.desktop_source_seeds import initialize
    bundled, root = tmp_path / "bundled", tmp_path / "data"
    bundled.mkdir()
    public = b'{"bookSourceName":"Public"}'
    checksum = hashlib.sha256(public).hexdigest()
    (bundled / ".desktop-seeds.sha256").write_text(
        f"{checksum}  public.json\n{checksum}  edited.json\n{checksum}  removed.json\n")
    (bundled / "public.json").write_bytes(public)
    (bundled / "edited.json").write_bytes(b"private credentials")
    (bundled / "custom.json").write_bytes(b"private rule")
    first = Path(initialize(root, bundled))
    assert [f.name for f in first.iterdir()] == ["public.json"]
    (first / "public.json").unlink()
    assert not list(Path(initialize(root, bundled)).iterdir())

def test_import_defers_private_seeds_and_owner_key(tmp_path):
    env = dict(os.environ, WR_DATA_DIR=str(tmp_path), WR_AUTH_PASSWORD="private-test",
               WR_PROFILE="desktop", WR_DEFER_INIT="1", WR_DISABLE_BACKGROUND="1")
    env.pop("WR_SOURCES_DIR", None)
    subprocess.run([sys.executable, "-c", "import app"], env=env, check=True,
                   cwd=Path(__file__).resolve().parents[1], timeout=30)
    assert not (tmp_path / "sources").exists()
    assert not (tmp_path / ".owner-session.sqlite3").exists()
