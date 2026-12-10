"""SMB 3 is verified against Samba, not a mocked HTTP response."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import os
import signal
import socket
import threading
import time

import pytest

from engine import private_smb as smb, private_dav as dav


@pytest.mark.parametrize("url", ["", "https://host/books", "smb://host", "smb://u:p@host/books", "smb://host:0/books",
    "smb://host/books/../other", "smb://host/books/%2e%2e/other", "smb://host/books/%2fetc", "smb://host/books/file:ads",
    "smb://host/books/x%00", "smb://host/books/xx.", "smb://host/books//x", "smb://host/books/a?x=1"])
def test_invalid_smb_address_is_rejected_without_connecting(url):
    with pytest.raises(dav.DavError):
        smb.Directory(url, "fixture", "password")


@pytest.fixture
def server(tmp_path):
    if os.environ.get("WR_RUN_SMB_TESTS") != "1":
        pytest.skip("Set WR_RUN_SMB_TESTS=1 with a separate Samba binary for real SMB tests")
    pytest.importorskip("smbprotocol")
    from smb_books_fixture import SmbBooksServer
    with SmbBooksServer(tmp_path / "samba") as origin:
        yield origin


def directory(server, path=""):
    values = server.connection(path)
    return smb.Directory(*(values[k] for k in ("url", "username", "password")))


def test_actual_encrypted_list_and_selected_file_match_original(server):
    folder = server.share / "观测 & 海岸"
    folder.mkdir()
    raw = "第一章 浮标\n本机共享的原件。".encode()
    (folder / "手记 第1.txt").write_bytes(raw)
    (folder / "不支持.mobi").write_bytes(b"not selected")
    client = directory(server)
    rows = client.page([], "")["items"]
    assert [r["name"] for r in rows] == [folder.name]
    file, = client.page([folder.name], "")["items"]
    assert file["name"] == "手记 第1.txt" and file["size"] == len(raw)
    with client.request("GET", [folder.name, file["name"]], file["etag"]) as res:
        assert res.opened.tree_connect.session.encrypt_data
        assert res.opened.connection.dialect >= 0x0300
        assert b"".join(dav.blocks(res, 4096, 5)) == raw


def test_changed_file_and_bad_credentials_are_not_cached(server):
    path = server.share / "手记.txt"
    path.write_bytes(b"old")
    client = directory(server)
    selected, = client.page([], "")["items"]
    path.write_bytes(b"new version")
    with pytest.raises(dav.DavError) as changed:
        with client.request("GET", [path.name], selected["etag"]):
            pytest.fail("stale directory must not yield a file")
    assert changed.value.status == 409
    values = server.connection()
    bad = smb.Directory(values["url"], values["username"], "wrong-fixture-password")
    with pytest.raises(dav.DavError) as denied:
        bad.page([], "")
    assert denied.value.status == 403 and values["password"] not in str(denied.value)
    fresh, = client.page([], "")["items"]
    with client.request("GET", [path.name], fresh["etag"]) as res:
        assert res.read1(4096) == b"new version"


def test_server_transparent_alias_is_not_a_client_filesystem_boundary(server):
    (server.share / "selected").mkdir()
    (server.share / "outside.txt").write_text("outside the selected directory")
    (server.share / "selected" / "door.txt").symlink_to(server.share / "outside.txt")
    client = directory(server, "selected")
    # Samba reports this as a normal file, even with OPEN_REPARSE_POINT. The
    # client must not promise a filesystem sandbox that the wire cannot prove.
    selected, = client.page([], "")["items"]
    with client.request("GET", [selected["name"]], selected["etag"]) as res:
        assert res.read1(4096) == b"outside the selected directory"
    for path in ([".."], ["../outside.txt"], ["/outside.txt"], ["\\other\\books"], ["a", ".."]):
        with pytest.raises(dav.DavError):
            client.page(path, "")
        with pytest.raises(dav.DavError):
            with client.request("GET", path):
                pytest.fail("client path escaped its SMB namespace")


def test_reported_reparse_point_is_never_read(monkeypatch):
    pytest.importorskip("smbprotocol")
    from smbprotocol.file_info import FileAttributes
    from smbprotocol import open as protocol
    calls = []
    class Link:
        file_attributes = FileAttributes.FILE_ATTRIBUTE_REPARSE_POINT
        def __init__(self, tree, name):
            calls.append(name)
        def create(self, *args):
            assert args[-1] & protocol.CreateOptions.FILE_OPEN_REPARSE_POINT
            assert args[3] == protocol.ShareAccess.FILE_SHARE_READ
    monkeypatch.setattr(protocol, "Open", Link)
    with pytest.raises(dav.DavError, match="服务器标明的链接") as failure:
        smb.Directory._open(object(), ["chosen", "door.txt"], False)
    assert failure.value.status == 409 and calls == ["chosen\\door.txt"]


def test_unavailable_desktop_crypto_is_a_clear_error_without_replacing_policy(monkeypatch):
    pytest.importorskip("spnego")
    from cryptography.exceptions import UnsupportedAlgorithm
    from spnego._ntlm_raw import crypto
    from engine import smb_ntlm
    import sys
    def unavailable(_key):
        raise UnsupportedAlgorithm("disabled by runtime policy")
    monkeypatch.setattr(crypto, "RC4Handle", unavailable)
    monkeypatch.setattr(smb_ntlm, "_prepared", False)
    monkeypatch.delattr(sys, "getandroidapilevel", raising=False)
    with pytest.raises(dav.DavError) as failure:
        smb_ntlm.prepare()
    assert failure.value.status == 503
    assert crypto.RC4Handle is unavailable and not smb_ntlm._prepared


def test_server_share_policy_can_deny_underlying_links(tmp_path):
    if os.environ.get("WR_RUN_SMB_TESTS") != "1":
        pytest.skip("Set WR_RUN_SMB_TESTS=1 for a separate Samba service")
    pytest.importorskip("smbprotocol")
    from smb_books_fixture import SmbBooksServer
    with SmbBooksServer(tmp_path / "no-links", follow_links=False) as server:
        (server.share / "real.txt").write_text("permitted")
        (server.share / "door.txt").symlink_to(server.share / "real.txt")
        client = directory(server)
        with pytest.raises(dav.DavError):
            with client.request("GET", ["door.txt"]) as response:
                response.read1(4096)
                pytest.fail("server-denied link content was read")
        with client.request("GET", ["real.txt"]) as res:
            assert res.read1(4096) == b"permitted"


def test_cancel_closes_only_its_socket_while_a_server_is_stalled(server):
    from smbprotocol.exceptions import SMBException
    (server.share / "held.txt").write_bytes(b"m" * (128 << 10))
    client = directory(server)
    sockets = []
    @contextmanager
    def monitor(sock):
        sockets.append(sock)
        yield
    with client.request("GET", ["held.txt"], monitor=monitor) as res, client.request("GET", ["held.txt"]) as other:
        assert len(res.read1(64 << 10)) == 64 << 10
        os.killpg(server.process.pid, signal.SIGSTOP)
        entered = threading.Event()
        def pending():
            entered.set()
            return res.read1(64 << 10)
        try:
            with ThreadPoolExecutor(1) as pool:
                job = pool.submit(pending)
                assert entered.wait(2)
                until = time.monotonic() + 2
                while not res.opened.connection.outstanding_requests and time.monotonic() < until:
                    time.sleep(.01)
                assert res.opened.connection.outstanding_requests
                sockets[0].shutdown(socket.SHUT_RDWR)
                with pytest.raises(SMBException):
                    job.result(timeout=3)
        finally:
            os.killpg(server.process.pid, signal.SIGCONT)
        assert len(other.read1(4096)) == 4096
    # A later reader gets a new dedicated session, not the departed connection.
    with client.request("GET", ["held.txt"]) as res:
        assert len(res.read1(4096)) == 4096


def test_server_without_smb3_is_not_silently_downgraded(tmp_path):
    if os.environ.get("WR_RUN_SMB_TESTS") != "1":
        pytest.skip("Set WR_RUN_SMB_TESTS=1 for a real SMB2-only server")
    pytest.importorskip("smbprotocol")
    from smb_books_fixture import SmbBooksServer
    with SmbBooksServer(tmp_path / "old-samba", smb2_only=True) as server:
        with pytest.raises(dav.DavError) as failure:
            directory(server).page([], "")
        assert failure.value.status == 409 and "SMB 1/2" in str(failure.value)
