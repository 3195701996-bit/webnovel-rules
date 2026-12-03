"""Send a confirmed local reading edition through the owner's configured SMTP relay."""
import hashlib
import json
import re
import smtplib
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path

from flask import Blueprint, abort, redirect, render_template, request, url_for

from engine import task_mail as mail
from engine.cleaning_review import kept_ids
from engine.reader_export import build_reader_export, reader_book_options
from server import state

bp = Blueprint("reader_mail", __name__)
LIMIT = 20 * 1024 * 1024
RECEIPTS = """CREATE TABLE IF NOT EXISTS reader_deliveries(
    id TEXT PRIMARY KEY, state TEXT NOT NULL, attempts INTEGER NOT NULL, detail TEXT NOT NULL)"""


def signature(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def settings(db):
    cfg = mail.config(db)
    row = db.execute("SELECT value FROM settings WHERE id=2").fetchone()
    return cfg, json.loads(row[0]) if row else ""


def public(cfg):
    return {k: v for k, v in mail.public(cfg).items() if k not in {"enabled", "recipient"}}


def read_settings():
    if mail.exists(state.DATA_DIR):
        with mail.database(state.DATA_DIR) as db:
            return settings(db)
    return mail.DEFAULT.copy(), ""


def receipt(db, ident):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reader_deliveries'").fetchone():
        row = db.execute("SELECT * FROM reader_deliveries WHERE id=?", (ident,)).fetchone()
        if row:
            return dict(row)
    return {"state": "", "attempts": 0, "detail": ""}


def selection(book, source=None, comic_id=None):
    if source is not None:
        source = state._safe_seg(source, "漫画源")
        options = dict(source=source, comic_id=state._safe_comic_id(source, comic_id),
                       format="cbz", direction=request.args.get("direction", "auto"))
        chapter = request.args.get("chapter_id")
        if chapter is not None:
            options["chapter_id"] = state._safe_seg(chapter, "章节")
        return options
    fmt = request.args.get("format", "epub")
    flags = {k: request.args.get(k, v) for k, v in (("clean", "1"), ("omit_promotions", "0"), ("vertical", "0"))}
    if "keep_missing" in request.args and request.args["keep_missing"] != "0":
        flags["keep_missing"] = request.args["keep_missing"]
    if fmt not in {"epub", "txt"} or any(v not in {"0", "1"} for v in flags.values()) or (
            fmt == "txt" and flags["vertical"] == "1"):
        abort(400, "导出选项无效")
    return dict(book=state._safe_seg(book, "书籍"), format=fmt, **flags)


def edition(options, preview):
    if "source" in options:
        from server.reader_mail_comic import edition as comic_edition
        return comic_edition(options, preview, LIMIT)
    key = options["book"]
    directory = Path(state.BOOKS_DIR) / key
    snapshot = state.load_book_state(str(directory / "_state.json"))
    if not snapshot:
        abort(404, "所选书已移除")
    meta = reader_book_options(key, snapshot)
    file, report = build_reader_export(str(directory), snapshot.get("chapters") or [], preview=preview,
        preserve=kept_ids(str(directory)), output_format=options["format"], clean=options["clean"] == "1",
        omit_promotions=options["omit_promotions"] == "1", keep_missing=options.get("keep_missing") == "1",
        vertical=options["vertical"] == "1", **meta)
    return file, report, meta["book_title"]


def identity(options, report, title, address):
    local, _, domain = address.rpartition("@")
    return signature([options, report["revision"], title, local, domain.lower()])


def confirmation(ident, cfg, attempts):
    return signature([ident, public(cfg), attempts])


def display(options=None, error="", code=200):
    cfg, address = read_settings()
    context = dict(cfg=public(cfg), address=address, settings_version=signature([public(cfg), address]),
                   error=error, book=bool(options))
    if options:
        try:
            _, report, title = edition(options, True)
        except (OSError, ValueError) as exc:
            context["error"] = "本地文件读取失败，请检查书库后重试" if isinstance(exc, OSError) else str(exc)
            return render_template("reader_mail.html", **context), 400
        ident = identity(options, report, title, address)
        last = None
        if mail.exists(state.DATA_DIR):
            with mail.database(state.DATA_DIR) as db:
                last = receipt(db, ident)
        context.update(report=report, title=title, fmt=options["format"], options=options, last=last,
                       confirm=confirmation(ident, cfg, last["attempts"] if last else 0))
    return render_template("reader_mail.html", **context), code


@bp.route("/settings/reader-mail", methods=["GET", "POST"])
@bp.route("/reader-mail/<book>", methods=["GET", "POST"])
@bp.route("/reader-mail/comic/<source>/<comic_id>", methods=["GET", "POST"])
def page(book=None, source=None, comic_id=None):
    options = selection(book, source, comic_id) if book or source else None
    if request.method != "POST":
        return display(options)
    action = request.form.get("action")
    try:
        if action == "send" and options:
            send(options, request.form.get("confirm", ""))
        elif action in ("address", "transport"):
            with mail.database(state.DATA_DIR, create=True) as db:
                db.execute("BEGIN IMMEDIATE")
                cfg, address = settings(db)
                if request.form.get("settings_version") != signature([public(cfg), address]):
                    raise Conflict("邮件设置已变化，请核对后重新保存")
                if action == "address":
                    address = request.form.get("address", "").strip()
                    db.execute("INSERT OR REPLACE INTO settings VALUES (2,?)",
                               (json.dumps(mail.mailbox(address) if address else ""),))
                else:
                    fields = dict(request.form)
                    try:
                        fields["port"] = int(fields.get("port", ""))
                    except ValueError as exc:
                        raise ValueError("请输入有效的 SMTP 端口") from exc
                    cfg.update(mail.transport_config(cfg, fields))
                    db.execute("INSERT OR REPLACE INTO settings VALUES (1,?)", (json.dumps(cfg),))
        else:
            abort(400, "请选择操作")
    except Conflict as exc:
        return display(options, str(exc), 409)
    except ValueError as exc:
        return display(options, str(exc), 400)
    return redirect(url_for(".page", saved=action if action != "send" else None, **(options or {})), code=303)


class Conflict(ValueError):
    pass


def send(options, expected):
    if not re.fullmatch("[a-f0-9]{64}", expected):
        raise Conflict("请先核对书目和阅读器邮箱")
    artifact, report, title = edition(options, False)
    with artifact:
        payload = artifact.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError("附件超过 20 MiB，请在导出页保存副本")
    with mail.database(state.DATA_DIR, create=True) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg, address = settings(db)
        if not cfg["host"] or not address:
            raise ValueError("请先保存 SMTP 与阅读器邮箱")
        ident = identity(options, report, title, address)
        db.execute(RECEIPTS)
        prior = receipt(db, ident)
        if prior["state"] in ("accepted", "unconfirmed") and expected in {
            confirmation(ident, cfg, prior["attempts"]), confirmation(ident, cfg, prior["attempts"] - 1)
        }:
            return
        if expected != confirmation(ident, cfg, prior["attempts"]):
            raise Conflict("书目、导出内容、投递设置或回执已变化，请重新核对")
        message = EmailMessage()
        filename = re.sub(r'[\x00-\x1f\x7f/\\]', "_", title)[:120] + "." + options["format"]
        message["Subject"] = "阅读副本 · " + filename
        message["From"], message["To"] = cfg["sender"], address
        message["Date"], message["Message-ID"] = formatdate(localtime=True), f"<{ident}@reader-mail.local>"
        unit = "页" if options["format"] == "cbz" else "章"
        message.set_content(f"随附已确认的阅读副本，共 {report['exported_count']} {unit}。")
        mime = {"epub": "application/epub+zip", "txt": "text/plain", "cbz": "application/vnd.comicbook+zip"}[options["format"]]
        main, sub = mime.split("/")
        message.add_attachment(payload, maintype=main, subtype=sub, filename=filename,
                               params={"charset": "utf-8"} if main == "text" else {})
        # Commit the reservation before SMTP DATA. A lost process or response must never replay it.
        db.execute("INSERT OR REPLACE INTO reader_deliveries VALUES (?,?,?,?)",
                   (ident, "unconfirmed", prior["attempts"] + 1, "投递已开始，尚无 SMTP 回执。请核对收件箱。"))
    try:
        mail.send_message(cfg, message)
    except mail.Unconfirmed:
        status, detail = "unconfirmed", "SMTP 回执未确认，请先核对收件箱。"
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        status, detail = "failed", f"发送失败（{getattr(exc, 'smtp_code', None) or type(exc).__name__}），请核对设置后重试。"
    else:
        status, detail = "accepted", "SMTP 已接收该副本。"
    with mail.database(state.DATA_DIR) as db:
        db.execute("UPDATE reader_deliveries SET state=?,detail=? WHERE id=?", (status, detail, ident))
