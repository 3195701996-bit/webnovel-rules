"""Close Chrome, receive real SMTP DATA, and restart the isolated self-hosted server."""
import base64
import json
import os
import shutil
import signal
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import pytest

pw = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parents[1]


def wait_for(read, timeout=15):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = read()
        if result:
            return result
        time.sleep(.05)
    pytest.fail("Timed out waiting for " + repr(read))


class Inbox(socketserver.StreamRequestHandler):
    def handle(self):
        def reply(line):
            self.wfile.write(line + b"\r\n")

        def start_tls():
            self.connection = self.server.tls.wrap_socket(self.connection, server_side=True)
            self.rfile = self.connection.makefile("rb")
            self.wfile = self.connection.makefile("wb", buffering=0)

        if self.server.security == "tls":
            start_tls()
        reply(b"220 localhost isolated inbox")
        while raw := self.rfile.readline():
            command = raw.partition(b" ")[0].strip().upper()
            if command in {b"EHLO", b"HELO"}:
                self.server.hellos.append(raw.split()[1].decode("ascii"))
            if command == b"EHLO" and self.server.security:
                reply(b"250-localhost")
                reply(b"250 AUTH PLAIN" if isinstance(self.connection, ssl.SSLSocket) else b"250 STARTTLS")
            elif command == b"STARTTLS":
                reply(b"220 Ready")
                start_tls()
            elif command == b"AUTH":
                if isinstance(self.connection, ssl.SSLSocket) and base64.b64decode(raw.split()[2]) == b"\0reader\0fixture":
                    self.server.authenticated = True
                    reply(b"235 OK")
                else:
                    reply(b"535 Invalid credentials")
            elif command in {b"EHLO", b"HELO", b"MAIL", b"RCPT", b"RSET"}:
                reply(b"250 localhost")
            elif command == b"QUIT":
                reply(b"221 bye")
                return
            elif command == b"DATA":
                reply(b"354 Send message")
                lines = []
                while line := self.rfile.readline():
                    if line == b".\r\n":
                        break
                    lines.append(line[1:] if line.startswith(b"..") else line)
                if self.server.reject:
                    reply(b"451 Inbox temporarily unavailable")
                    continue
                path = self.server.root / f"message-{len(self.server.messages) + 1}.eml"
                path.write_bytes(b"".join(lines))
                self.server.messages.append(path)
                if self.server.hold:
                    self.server.release.wait(12)
                reply(b"250 Message stored")
            else:
                reply(b"502 unsupported")


@pytest.fixture
def inbox(tmp_path):
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Inbox) as smtp:
        smtp.daemon_threads = True
        smtp.root, smtp.messages = tmp_path, []
        smtp.hellos = []
        smtp.security, smtp.authenticated = "", False
        smtp.reject = smtp.hold = False
        smtp.release = threading.Event()
        thread = threading.Thread(target=smtp.serve_forever, daemon=True)
        thread.start()
        try:
            yield smtp
        finally:
            smtp.release.set()
            smtp.shutdown()
            thread.join()


@pytest.fixture
def host(tmp_path):
    data = tmp_path / "library"
    data.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    # This probe only checks our own loopback process, not an outbound route.
    # urllib's global opener may retain a previous test's proxy configuration.
    local = build_opener(ProxyHandler({}))
    env = {k: v for k, v in os.environ.items() if not k.startswith("WR_")}
    env.update(WR_DATA_DIR=str(data), WR_SOURCES_DIR=str(tmp_path / "sources"),
               WR_DISABLE_BACKGROUND="1", WR_BG_TASK_MAIL="1", WR_DEFER_INIT="1",
               WR_SSRF_SKIP_DNS="1", PYTHONPATH=str(ROOT), PYTHONUNBUFFERED="1")

    @contextmanager
    def running():
        with (tmp_path / "server.log").open("ab") as log:
            proc = subprocess.Popen([sys.executable, "tests/task_mail_process.py", "--port", str(port)],
                                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                def live():
                    assert proc.poll() is None
                    try:
                        with local.open(base + "/api/health", timeout=1) as res:
                            return json.load(res)["ok"]
                    except OSError:
                        return False
                try:
                    wait_for(live)
                except BaseException:
                    if proc.poll() is None and hasattr(signal, 'SIGUSR1'):
                        proc.send_signal(signal.SIGUSR1)
                        time.sleep(.1)
                    print('Isolated mail server startup output:\n' + (tmp_path / 'server.log').read_text(errors='replace'))
                    raise
                yield
            finally:
                proc.kill()
                proc.wait(timeout=8)

    return base, data, running


@pytest.fixture
def browser():
    with pw.sync_playwright() as p:
        try:
            chrome = p.chromium.launch(channel="chrome")
        except pw.Error as exc:
            if "not found" in str(exc).lower() or "doesn't exist" in str(exc):
                pytest.skip("Chrome 未安装")
            raise
        with chrome:
            yield chrome


def setup(page, base, smtp):
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="下载任务邮件提醒").click()
    pw.expect(page.locator("#save")).to_be_enabled()
    page.get_by_label("启用任务邮件").check()
    page.get_by_label("SMTP 主机").fill("127.0.0.1")
    page.get_by_label("端口").fill(str(smtp.server_address[1]))
    page.get_by_label("连接方式").select_option("loopback")
    page.get_by_label("发件邮箱").fill("local@reader.test")
    page.get_by_label("收件邮箱").fill("inbox@reader.test")
    page.get_by_role("button", name="保存邮件设置").press("Enter")
    pw.expect(page.get_by_role("status")).to_have_text("邮件设置已保存")


def start(context, base, data, name):
    response = context.request.post(base + "/api/tasks", data={"source_uid": "mail-test",
                                    "book_url": "https://library.example/" + name})
    assert response.status == 202, response.text()
    wait_for(lambda: (data / (name + ".started")).exists())
    return response.json()["id"]


def watch(page, base, tid):
    page.goto(base + "/tasks_page")
    row = page.locator('tr[data-task-id="' + tid + '"]')
    row.get_by_role("link", name="邮件提醒").press("Enter")
    arm = page.get_by_role("button", name="为此任务开启邮件提醒")
    pw.expect(arm).to_be_enabled()
    arm.press("Enter")
    pw.expect(page.get_by_text("等待任务结束", exact=False)).to_be_visible()


def receipt(context, base, state):
    rows = context.request.get(base + "/api/task-mail").json()["notices"]
    return next((row for row in rows if row["state"] == state), None)


def read_mail(path, outcome, name):
    message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    assert not message.defects and message.get_content_type() == "text/plain"
    assert str(message["To"]) == "inbox@reader.test" and str(message["From"]) == "local@reader.test"
    assert message["Subject"] == outcome + " · 港口手记 " + name
    assert "港口手记 " + name in message.get_content() and outcome in message.get_content()
    return message


@pytest.mark.parametrize("width,name", [(320, "empty"), (1280, "voyage")])
def test_delivery_after_web_exit_and_retry(host, inbox, browser, tmp_path, width, name):
    base, data, running = host
    with browser.new_context(viewport={"width": width, "height": 800}) as ctx:
        with running():
            page = ctx.new_page()
            setup(page, base, inbox)
            tid = start(ctx, base, data, name)
            quiet = start(ctx, base, data, "quiet")
            watch(page, base, tid)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=tmp_path / f"armed-{width}.png", full_page=True)
            page.close()
            assert not ctx.pages and not inbox.messages
            inbox.reject = width == 320
            (data / "quiet.release").touch()
            (data / (name + ".release")).touch()
            wait_for(lambda: ctx.request.get(base + "/api/tasks/" + quiet).json()["status"] == "done")
            if inbox.reject:
                fail = wait_for(lambda: receipt(ctx, base, "failed"))
                assert fail["attempts"] == 1 and "451" in fail["error"] and not inbox.messages
            else:
                # Anything accepted before restart must not be sent again.
                wait_for(lambda: receipt(ctx, base, "sent"))
        with running():
            page = ctx.new_page()
            page.goto(base + "/settings/task-mail")
            if inbox.reject:
                pw.expect(page.get_by_text("发送失败", exact=False)).to_be_visible()
                page.screenshot(path=tmp_path / "smtp-failure-320.png", full_page=True)
                inbox.reject = False
                page.get_by_role("button", name="重试发送").press("Enter")
            wait_for(lambda: receipt(ctx, base, "sent"))
            page.get_by_role("button", name="刷新记录").click()
            pw.expect(page.get_by_text("SMTP 已接收", exact=False)).to_be_visible()
            page.screenshot(path=tmp_path / f"received-{width}.png", full_page=True)
            mail, = inbox.messages
            msg = read_mail(mail, "下载失败" if width == 320 else "下载完成", name)
            assert tid in msg.get_content()
            if width == 320:
                assert "目录为空" in msg.get_content()
            else:
                assert "2 / 2" in msg.get_content()
                assert any("合成书库的本地章节正文" in f.read_text() for f in data.rglob("book.txt"))
            row = receipt(ctx, base, "sent")
            assert row["attempts"] == (2 if width == 320 else 1)
            assert msg["Message-ID"] == f"<{row['id']}@task-mail.local>"
            assert len(ctx.request.get(base + "/api/task-mail").json()["notices"]) == 1


def test_process_loss_before_terminal_and_during_smtp(host, inbox, browser, tmp_path):
    base, data, running = host
    with browser.new_context() as ctx:
        with running():
            page = ctx.new_page()
            setup(page, base, inbox)
            tid = start(ctx, base, data, "restart")
            watch(page, base, tid)
            page.close()
        inbox.hold = True
        with running():
            wait_for(lambda: inbox.messages)
            assert receipt(ctx, base, "sending")
            message = read_mail(inbox.messages[0], "下载已停止", "restart")
            assert tid in message.get_content() and "上次运行" in message.get_content()
        inbox.hold = False
        inbox.release.set()
        with running():
            row = wait_for(lambda: receipt(ctx, base, "uncertain"))
            assert row["attempts"] == len(inbox.messages) == 1
            page = ctx.new_page()
            page.goto(base + "/settings/task-mail")
            pw.expect(page.get_by_text("送达未确认", exact=False)).to_be_visible()
            page.screenshot(path=tmp_path / "uncertain.png", full_page=True)
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.get_by_role("button", name="重试发送").click()
            assert receipt(ctx, base, "uncertain")
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="重试发送").click()
            wait_for(lambda: receipt(ctx, base, "sent"))
            assert len(inbox.messages) == 2
            assert read_mail(inbox.messages[-1], "下载已停止", "restart")["Message-ID"] == message["Message-ID"]


def test_manga_followup_batch_and_explicit_cancellation(host, inbox, browser, tmp_path):
    from PIL import Image

    base, data, running = host
    with running(), browser.new_context(viewport={"width": 390, "height": 844}) as ctx:
        page = ctx.new_page()
        setup(page, base, inbox)
        url = base + "/api/manga/baozi/harbour/download"
        def queue(chapter):
            result = ctx.request.post(url, data={"title": "灯塔图录", "chapters": [chapter]})
            assert result.ok and result.json()["ok"]

        queue("c1")
        wait_for(lambda: (data / "c1.started").exists())
        watch(page, base, "manga_baozi:harbour")
        page.get_by_role("button", name="撤销提醒").click()
        pw.expect(page.get_by_text("已撤销", exact=False)).to_be_visible()
        page.get_by_role("button", name="为此任务开启邮件提醒").click()
        pw.expect(page.get_by_text("等待任务结束", exact=False)).to_be_visible()
        queue("c2")
        page.close()
        (data / "c1.release").touch()
        wait_for(lambda: (data / "c2.started").exists())
        assert receipt(ctx, base, "waiting") and not inbox.messages
        (data / "c2.release").touch()
        sent = wait_for(lambda: receipt(ctx, base, "sent"))
        assert sent["task"] == "manga_baozi:harbour" and sent["attempts"] == 1
        paths = list(data.rglob("0000.jpg"))
        assert {f.parent.name for f in paths} == {"c1", "c2"}
        for jpg in paths:
            with Image.open(jpg) as image:
                assert image.size == (600, 900)
        path, = inbox.messages
        msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
        assert msg["Subject"] == "下载完成 · 灯塔图录"
        assert msg["Message-ID"] == f"<{sent['id']}@task-mail.local>"


@pytest.mark.parametrize("security", ["tls", "starttls"])
def test_authenticated_tls_relay(inbox, tmp_path, monkeypatch, security):
    from engine import task_mail
    def no_reverse_dns(*args, **kwargs):
        pytest.fail("SMTP must not resolve the local machine name before greeting")
    monkeypatch.setattr(socket, "getfqdn", no_reverse_dns)

    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("测试 TLS 收件箱需要 openssl 生成临时证书")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    cnf = tmp_path / "openssl.cnf"
    cnf.write_text("[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n[dn]\nCN=localhost\n"
                   "[ext]\nsubjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:TRUE\n"
                   "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign\n"
                   "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n")
    subprocess.run([openssl, "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-config", cnf, "-keyout", key, "-out", cert], check=True, capture_output=True)
    inbox.security = security
    inbox.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    inbox.tls.load_cert_chain(cert, key)
    task_mail.configure(tmp_path, {"enabled": True, "host": "127.0.0.1", "port": inbox.server_address[1],
                                  "sender": "local@reader.test", "recipient": "inbox@reader.test",
                                  "security": security, "username": "reader", "password": "fixture"})
    job = {"id": "t1", "status": "running", "title": "港口手记 TLS", "created_at": "a"}
    task_mail.subscribe(tmp_path, "t1", job, job["title"], "a")
    task_mail.persisted(tmp_path, {**job, "status": "done"})
    assert task_mail.dispatch(tmp_path)
    failed, = task_mail.view(tmp_path)[1]
    assert failed["state"] == "failed" and not inbox.authenticated and not inbox.messages
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    task_mail.change(tmp_path, failed["id"], "retry")
    assert task_mail.dispatch(tmp_path)
    assert inbox.authenticated and task_mail.view(tmp_path)[1][0]["state"] == "sent"
    assert inbox.hellos and set(inbox.hellos) == {"[127.0.0.1]"}
    mail, = inbox.messages
    read_mail(mail, "下载完成", "TLS")


def test_loopback_smtp_greeting_needs_no_local_reverse_dns(inbox, monkeypatch):
    from email.message import EmailMessage
    from engine import task_mail
    def no_reverse_dns(*args, **kwargs):
        pytest.fail("SMTP must not resolve the local machine name before greeting")
    monkeypatch.setattr(socket, "getfqdn", no_reverse_dns)
    cfg = {**task_mail.DEFAULT, "host": "127.0.0.1", "port": inbox.server_address[1], "security": "loopback"}
    message = EmailMessage()
    message["From"], message["To"] = "local@reader.test", "inbox@reader.test"
    message.set_content("本地 SMTP 握手样本。")
    task_mail.send_message(cfg, message)
    assert inbox.hellos == ["[127.0.0.1]"]
    assert len(inbox.messages) == 1


def test_competing_senders_share_one_receipt(inbox, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from engine import task_mail

    task_mail.configure(tmp_path, {"enabled": True, "host": "127.0.0.1", "security": "loopback",
                                  "port": inbox.server_address[1], "sender": "local@reader.test",
                                  "recipient": "inbox@reader.test"})
    job = {"id": "t1", "status": "running", "title": "港口手记 并发", "created_at": "a"}
    task_mail.subscribe(tmp_path, "t1", job, job["title"], "a")
    task_mail.persisted(tmp_path, {**job, "status": "done"})
    inbox.hold = True
    with ThreadPoolExecutor(max_workers=2) as pool:
        sending = pool.submit(task_mail.dispatch, tmp_path)
        try:
            wait_for(lambda: inbox.messages)
            assert not pool.submit(task_mail.dispatch, tmp_path).result(timeout=3)
            assert task_mail.view(tmp_path)[1][0]["state"] == "sending"
        finally:
            inbox.release.set()
        assert sending.result(timeout=3)
    assert not task_mail.dispatch(tmp_path)
    mail, = inbox.messages
    read_mail(mail, "下载完成", "并发")
