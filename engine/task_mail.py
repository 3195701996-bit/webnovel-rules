"""One-shot subscriptions to committed download outcomes and a durable SMTP outbox."""
import ipaddress
import json
import logging
import re
import smtplib
import sqlite3
import ssl
import time
from contextlib import closing, contextmanager, suppress
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path
from uuid import uuid4

from . import config as engine_config

DEFAULT = {"enabled": False, "host": "", "port": 587, "security": "starttls",
           "sender": "", "recipient": "", "username": "", "password": ""}
ACTIVE = {"running", "queued", "paused"}
TERMINAL = {"done", "error", "stopped"}


def folder(root):
    return Path(root) / "task-mail"


@contextmanager
def database(root, *, create=False):
    directory = folder(root)
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "outbox.sqlite3", timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        if create:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS notices(
                    id TEXT PRIMARY KEY, task TEXT NOT NULL, generation TEXT NOT NULL, title TEXT NOT NULL,
                    recipient TEXT NOT NULL, state TEXT NOT NULL, outcome TEXT DEFAULT '', body TEXT DEFAULT '',
                    error TEXT DEFAULT '', attempts INTEGER DEFAULT 0, updated REAL NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_waiting ON notices(task,generation) WHERE state='waiting';
                CREATE INDEX IF NOT EXISTS by_state ON notices(state,updated);
            """)
        yield db


def exists(root):
    return (folder(root) / "outbox.sqlite3").is_file()


def config(db):
    row = db.execute("SELECT value FROM settings WHERE id=1").fetchone()
    return json.loads(row[0]) if row else DEFAULT.copy()


def public(cfg):
    return {**{k: v for k, v in cfg.items() if k != "password"}, "has_password": bool(cfg["password"])}


def text_value(value, limit=254):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("输入含无效字符或超过长度限制")
    return value


def mailbox(value):
    try:
        addr = Address(addr_spec=text_value(value))
        if not addr.username or not addr.domain or addr.addr_spec != value or not value.isascii():
            raise ValueError()
    except (HeaderParseError, ValueError, TypeError, IndexError) as exc:
        raise ValueError("请输入单个完整的邮箱地址") from exc
    return value


TRANSPORT = ("host", "port", "security", "sender", "username", "password")


def transport_config(old, data):
    cfg = {field: old[field] for field in TRANSPORT}
    for field in ("host", "security", "sender", "username"):
        cfg[field] = text_value(data.get(field, "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9.:\-]+", cfg["host"]):
        raise ValueError("请输入 SMTP 主机名或 IP 地址")
    port = data.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("SMTP 端口须在 1 到 65535 之间")
    cfg["port"] = port
    if cfg["security"] not in {"starttls", "tls", "loopback"}:
        raise ValueError("请选择 SMTP 连接方式")
    cfg["sender"] = mailbox(cfg["sender"])
    identity = ("host", "port", "security", "username")
    # A masked password may only be reused with the exact same server and account.
    password = text_value(data.get("password", ""), 1024)
    if password or any(old[k] != cfg[k] for k in identity):
        cfg["password"] = password
    if cfg["security"] == "loopback":
        try:
            local = ipaddress.ip_address(cfg["host"]).is_loopback
        except ValueError:
            local = False
        if not local or cfg["username"] or cfg["password"]:
            raise ValueError("本机明文中继仅支持回环 IP 和免认证连接")
    if bool(cfg["username"]) != bool(cfg["password"]):
        raise ValueError("认证需要同时填写账号和密码")
    return cfg


def configure(root, data):
    if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
        raise ValueError("请选择是否启用邮件提醒")
    with database(root, create=True) as db:
        db.execute("BEGIN IMMEDIATE")
        old = config(db)
        cfg = {**old, "enabled": data["enabled"]}
        if cfg["enabled"]:
            cfg.update(transport_config(old, data))
            cfg["recipient"] = mailbox(text_value(data.get("recipient", "")).strip())
        if not cfg["enabled"] or cfg["recipient"] != old["recipient"]:
            db.execute("""UPDATE notices SET state='cancelled', error=?, updated=?
                        WHERE state IN ('waiting','pending','failed','uncertain')""",
                       ("邮件已关闭或收件地址已更换", time.time()))
        db.execute("INSERT OR REPLACE INTO settings VALUES (1,?)", (json.dumps(cfg),))


def generation(job):
    return str(job.get("mail_attempt") or job.get("started_at") or job.get("created_at") or "")


def subscribe(root, key, job, title, expected):
    current = generation(job)
    if not current or current != expected or job.get("status") not in ACTIVE:
        raise ValueError("任务已结束或已换批，请刷新后核对")
    if not exists(root):
        raise ValueError("请先配置并启用 SMTP")
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg = config(db)
        if not cfg["enabled"]:
            raise ValueError("请先启用邮件提醒")
        db.execute("""INSERT OR IGNORE INTO notices(id,task,generation,title,recipient,state,updated)
                    VALUES(?,?,?,?,?,'waiting',?)""",
                   (uuid4().hex, key, current, title, cfg["recipient"], time.time()))


def change(root, ident, action):
    allowed = {"cancel": ("waiting", "pending", "failed", "uncertain"), "retry": ("failed", "uncertain")}
    if not isinstance(action, str) or action not in allowed or not exists(root):
        raise ValueError("无此提醒操作")
    with database(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM notices WHERE id=?", (ident,)).fetchone()
        if not row or row["state"] not in allowed[action]:
            raise ValueError("提醒状态已变化，请刷新后核对")
        cfg = config(db)
        if action == "retry" and (not cfg["enabled"] or cfg["recipient"] != row["recipient"]):
            raise ValueError("请先核对收件邮箱并启用邮件提醒")
        db.execute("UPDATE notices SET state=?,error='',updated=? WHERE id=?",
                   ("pending" if action == "retry" else "cancelled", time.time(), ident))


def view(root):
    if not exists(root):
        return public(DEFAULT), []
    with database(root) as db:
        rows = db.execute("""SELECT id, task, generation, title, recipient, state, outcome, error, attempts, updated
                          FROM notices WHERE state NOT IN ('sent','cancelled') OR id IN
                          (SELECT id FROM notices WHERE state IN ('sent','cancelled') ORDER BY updated DESC LIMIT 50)
                          ORDER BY updated DESC""")
        return public(config(db)), [dict(row) for row in rows]


def capture(db, row, job):
    if job.get("status") not in TERMINAL or generation(job) != row["generation"]:
        return
    progress = job.get("progress") or job
    failed = int(progress.get("failed_chapters") or progress.get("failed") or 0)
    done = progress.get("completed", progress.get("done", 0))
    outcome = {"error": "下载失败", "stopped": "下载已停止", "done": "下载完成"}[job["status"]]
    if job["status"] == "done" and (failed or job.get("has_failed_warning") or job.get("bad_page_count")):
        outcome = "下载完成，有缺失"
    title = str(progress.get("book_name") or job.get("title") or row["title"])
    scope = "本批章节进度" if row["task"].startswith("manga_") else "章节进度"
    body = [title, outcome, f"{scope}：{done or 0} / {progress.get('total') or '未知'}"]
    if failed:
        body.append(f"失败章节：{failed}")
    if job.get("bad_page_count"):
        body.append(f"源站坏页：{job['bad_page_count']}")
    reason = job.get("stop_reason") or job.get("error")
    if reason:
        body.append(str(reason)[:320])
    db.execute("""UPDATE notices SET state='pending',title=?,outcome=?,body=?,updated=?
               WHERE id=? AND state='waiting'""",
               (title, outcome, "\n".join(body), time.time(), row["id"]))


def persisted(root, jobs, *, manga=False):
    """Called after the authoritative atomic write. Never perform network I/O on a download thread."""
    if engine_config.IS_MOBILE:
        return
    try:
        if not exists(root):
            return
        with database(root) as db:
            if manga:
                for row in db.execute("SELECT * FROM notices WHERE state='waiting' AND substr(task,1,6)='manga_'"):
                    job = jobs.get(row["task"][6:])
                    if job:
                        capture(db, row, job)
            elif jobs.get("status") in TERMINAL:
                for row in db.execute("SELECT * FROM notices WHERE state='waiting' AND task=?", (jobs["id"],)):
                    capture(db, row, jobs)
    except Exception:  # The task snapshot already committed; mail must never overturn that outcome.
        logging.getLogger(__name__).exception("邮件提醒等待从下载快照恢复")


def reconcile(root, lookup):
    if not exists(root):
        return
    with database(root) as db:
        waiting = db.execute("SELECT * FROM notices WHERE state='waiting'").fetchall()
    for row in waiting:
        try:
            job = lookup(row["task"], row["generation"])
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("无法读取下载快照，保留订阅 %s", row["id"])
            continue
        with database(root) as db:
            if not job or generation(job) != row["generation"]:
                db.execute("""UPDATE notices SET state='cancelled',error='原任务已移除或换批',updated=?
                           WHERE id=? AND state='waiting'""", (time.time(), row["id"]))
            else:
                capture(db, row, job)


class Unconfirmed(Exception):
    pass


def deliver(cfg, row):
    message = EmailMessage()
    clean_title = " ".join(row["title"].splitlines())[:120]
    message["Subject"] = f"{row['outcome']} · {clean_title}"
    message["From"], message["To"] = cfg["sender"], row["recipient"]
    message["Message-ID"] = f"<{row['id']}@task-mail.local>"
    message["Date"] = formatdate(localtime=True)
    message.set_content(row["body"] + "\n\n任务：" + row["task"])
    send_message(cfg, message)


def send_message(cfg, message):
    # smtplib otherwise resolves getfqdn() for EHLO outside its socket timeout.
    # Supply a placeholder, then use the connected interface's numeric address.
    opts = {"host": cfg["host"], "port": cfg["port"], "timeout": 8, "local_hostname": "localhost"}
    if cfg["security"] == "tls":
        conn = smtplib.SMTP_SSL(**opts, context=ssl.create_default_context())
    else:
        conn = smtplib.SMTP(**opts)
    try:
        local = ipaddress.ip_address(conn.sock.getsockname()[0].split("%", 1)[0])
        conn.local_hostname = "[" + ("IPv6:" if local.version == 6 else "") + str(local) + "]"
        if cfg["security"] == "starttls":
            conn.starttls(context=ssl.create_default_context())
        if cfg["username"]:
            conn.login(cfg["username"], cfg["password"])
        try:
            conn.send_message(message)
        except OSError as exc:
            # SMTP response exceptions also subclass OSError. A negative server
            # reply is definitive; a dropped transport during DATA is ambiguous.
            if isinstance(exc, smtplib.SMTPException) and not isinstance(exc, smtplib.SMTPServerDisconnected):
                raise
            raise Unconfirmed from exc
        # A successful DATA response acknowledges delivery to this SMTP relay.
        with suppress(smtplib.SMTPException, OSError):
            conn.quit()
    finally:
        conn.close()


def dispatch(root):
    """OS-released SQLite writer lease serializes delivery, including recovery after process loss."""
    if not exists(root):
        return False
    with closing(sqlite3.connect(folder(root) / "sender.lock", timeout=0)) as lease:
        try:
            lease.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                return False
            raise
        with database(root) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""UPDATE notices SET state='uncertain', error='上次发送中断，请核对收件箱', updated=?
                       WHERE state='sending'""", (time.time(),))
            cfg = config(db)
            if not cfg["enabled"]:
                return False
            row = db.execute("SELECT * FROM notices WHERE state='pending' AND recipient=? ORDER BY updated LIMIT 1",
                             (cfg["recipient"],)).fetchone()
            if not row:
                return False
            db.execute("UPDATE notices SET state='sending', attempts=attempts+1,updated=? WHERE id=?",
                       (time.time(), row["id"]))
        try:
            deliver(cfg, row)
            status, error = "sent", ""
        except Unconfirmed:
            status, error = "uncertain", "未收到完整 SMTP 回执，请核对收件箱"
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            code = getattr(exc, "smtp_code", None)
            status = "failed"
            error = f"SMTP {code or type(exc).__name__}，请检查连接、邮箱和认证设置"
        with database(root) as db:
            db.execute("UPDATE notices SET state=?,error=?,updated=? WHERE id=?",
                       (status, error, time.time(), row["id"]))
        return True
