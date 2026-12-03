"""Batch receipts live in the same atomic metadata records as their edition's edits."""
import json
import re
import sqlite3
import time
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, jsonify, request

from engine.app_utils import atomic_write, read_progress_map
from engine.txt_catalog import catalog_change
from server import catalog_match as match, edition_links, shelf_catalog, shelves, state

bp = Blueprint("bulk_metadata", __name__)
LABELS = {"author": "作者", "series": "系列", "description": "简介"}
LIMITS = {"author": 300, "series": 300, "description": 8000}
ID = re.compile(r"[a-f0-9]{32}")


def directory():
    return Path(state.DATA_DIR, "bulk-metadata")


def catalog():
    entries = shelf_catalog.catalog_entries(shelves._groups(read_progress_map(shelves._path())))
    for ident, label in edition_links.version_labels().items():
        if ident in entries:
            entries[ident]["label"] = label
    return entries


def edition(row):
    book = match.Edition(row["key"], row["source"] if row["kind"] == "manga" else "")
    book.fields = {**book.fields, "series": "series"}
    return book


def reference(row):
    return {k: row[k] for k in ("kind", "key", "source", "title", "label") if k in row}


def preview(data, entries):
    selection, edits = data.get("selection"), data.get("edits")
    if (not isinstance(selection, list) or not 1 <= len(selection) <= 100
            or not all(isinstance(s, str) for s in selection) or len(set(selection)) != len(selection)):
        raise ValueError("请选择 1 至 100 个不同版本")
    if not isinstance(edits, dict) or not edits or set(edits) - LABELS.keys():
        raise ValueError("请选择要修改的字段")
    for field, value in edits.items():
        if (not isinstance(value, str) or not value.strip() or len(value) > LIMITS[field]
                or any(ord(c) < 32 and (field != "description" or c not in "\n\r\t") for c in value)):
            raise ValueError(f"{LABELS[field]}为空、过长或含控制字符")
    rows = []
    for ident in selection:
        item = entries.get(ident)
        if item is None:
            raise match.Conflict("所选版本已离开书架，请重新选择")
        row = dict(reference(item), id=ident, fields={})
        book = edition(row)
        unreadable = ""
        try:
            record, display, revision = book.snapshot()
            row.update(identity=book.identity(record), revision=revision)
        except FileNotFoundError:
            unreadable = "尚无本地书籍资料"
            record, display = None, {}
        except ValueError:
            unreadable = "已有资料无法核对"
            record, display = None, {}
        for field, text in edits.items():
            new = text.strip()
            old = display.get(field) or item.get(field) or ""
            reason = ""
            if record is None:
                reason = unreadable
            elif field not in book.fields:
                reason = "此类型不支持个人" + LABELS[field]
            elif old == new:
                reason = "与当前值相同"
            row["fields"][field] = dict(old=old, new=new, reason=reason)
            if not reason:
                row["fields"][field]["before"] = book.values(record).get(book.fields[field])
        rows.append(row)
    return rows


def history_path(batch):
    if not isinstance(batch, str) or not ID.fullmatch(batch):
        raise ValueError("批次编号无效")
    return directory() / (batch + ".json")


def load(batch):
    log = match.read(history_path(batch))
    if log is None:
        raise match.Conflict("此书库没有该批次")
    return log


def public(log, *, inspect=False):
    rows = []
    for row in log["rows"]:
        fields = {k: {n: v for n, v in change.items() if n != "before"}
                  for k, change in row["fields"].items()}
        if inspect:
            book = edition(row)
            try:
                record, current, _ = book.snapshot()
                owned = record.get("bulk_receipts", {}).get(log["batch"], [])
                if book.identity(record) != row.get("identity"):
                    owned = []
            except (FileNotFoundError, ValueError):
                record, current, owned = {}, {}, []
            for k, field in fields.items():
                field["applied"] = k in owned
                if k in owned and book.values(record).get(book.fields[k]) != field["new"]:
                    field["later"] = current.get(k, "")
                pending = row.get("restoring", {})
                if k in pending and not field["applied"]:
                    field["result"] = pending[k]
        rows.append(dict(reference(row), id=row["id"], fields=fields, note=row.get("note", "")))
    return {k: log[k] for k in ("batch", "stamp", "status", "revision")} | {"rows": rows}


def change_row(row, batch, undo, checkpoint):
    wanted = {k: v for k, v in row["fields"].items() if not v["reason"]}
    if not wanted:
        return
    book = edition(row)
    if book.novel and not book.guard.is_file():
        row["note"] = "本地版本已移除"
        return
    with book.write_lock():
        try:
            record, _, revision = book.snapshot()
        except (FileNotFoundError, ValueError):
            row["note"] = "本地版本已移除或资料无法核对"
            return
        if book.identity(record) != row["identity"]:
            row["note"] = "版本已更换"
            return
        receipts = dict(record.get("bulk_receipts", {}))
        owned = receipts.get(batch, [])
        # Resolve a crash between the atomic edition write and recording the result.
        for k, result in row.pop("restoring", {}).items():
            if k not in owned:
                row["fields"][k]["result"] = result
        if undo is None:
            if owned:  # Apply already committed, even if recording the batch progress was interrupted.
                row["note"] = "已应用"
                return
            if revision != row["revision"] or any(
                    book.values(record).get(book.fields[k]) != v["before"] for k, v in wanted.items()):
                row["note"] = "预览后资料已变化，已跳过"
                return
            values = {book.fields[k]: v["new"] for k, v in wanted.items()}
            receipts[batch] = list(wanted)
            row["note"] = "已应用"
        else:
            chosen = [k for k in owned if k in undo]
            if not chosen:
                return
            before = {book.fields[k]: wanted[k]["before"] for k in chosen}
            after = {book.fields[k]: match.digest(wanted[k]["new"]) for k in chosen}
            values = match.restorable_fields(before, after, book.values(record))
            row["restoring"] = {k: "已恢复" if book.fields[k] in values else "已保留后续编辑" for k in chosen}
            checkpoint()
            remaining = [k for k in owned if k not in chosen]
            if remaining:
                receipts[batch] = remaining
            else:
                del receipts[batch]
            row["note"] = "已处理撤销"
        current = dict(record)
        if receipts:
            current["bulk_receipts"] = receipts
        else:
            current.pop("bulk_receipts", None)
        book.write(book.updated(current, values))
        for k, result in row.pop("restoring", {}).items():
            row["fields"][k]["result"] = result


def mutate(data):
    batch, action = data.get("batch"), data.get("action")
    path = history_path(batch)
    root = path.parent
    root.mkdir(parents=True, exist_ok=True)
    with catalog_change(root):
        entries = catalog()
        if path.exists():
            log = load(batch)
            if action == "apply" and log["revision"] != data.get("revision"):
                raise match.Conflict("批次与预览不符")
        elif action == "apply":
            rows = preview(data, entries)
            revision = match.digest(rows)
            if not any(not f["reason"] for row in rows for f in row["fields"].values()):
                raise ValueError("预览中没有需要修改的字段")
            if revision != data.get("revision"):
                raise match.Conflict("预览后资料已变化，请重新预览")
            log = dict(batch=batch, revision=revision, stamp=int(time.time()), status="pending", rows=rows)
            atomic_write(path, log)  # Durable intent before the first edition write.
        else:
            raise match.Conflict("此书库没有该批次")
        undo = None
        if action == "undo":
            undo = data.get("targets")
            options = {r["id"]: r["fields"] for r in log["rows"]}
            if not isinstance(undo, dict) or not undo:
                raise ValueError("请选择要撤销的版本和字段")
            for ident, keys in undo.items():
                if (ident not in options or not isinstance(keys, list) or not keys
                        or not all(isinstance(k, str) and k in options[ident] for k in keys)):
                    raise ValueError("撤销范围超出原批次")
            log["status"] = "undo"
            atomic_write(path, log)  # A delayed apply retry must never resurrect an undone field.
        elif log["status"] != "pending":
            return public(log, inspect=True)
        for row in log["rows"]:
            if undo is not None and row["id"] not in undo and not row.get("restoring"):
                continue
            if row["id"] not in entries:
                row["note"] = "版本已离开书架"
                continue
            change_row(row, batch, None if undo is None else undo.get(row["id"], []),
                       lambda: atomic_write(path, log))
        if undo is None:
            log["status"] = "applied"
        atomic_write(path, log)
        return public(log, inspect=True)


@bp.route("/api/bulk-metadata", methods=["GET", "POST"])
def api():
    try:
        if request.method == "GET" and "batch" in request.args:
            result = public(load(request.args["batch"]), inspect=True)
        elif request.method == "GET":
            items = [dict(reference(v), id=k, author=v.get("author", ""), series=v.get("series", ""))
                     for k,v in catalog().items()]
            history = sorted(directory().glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
            result = dict(items=items, batches=[dict(id=p.stem, time=int(p.stat().st_mtime))
                                                 for p in history if ID.fullmatch(p.stem)])
        else:
            if not request.is_json:
                raise ValueError("请提交 JSON 对象")
            raw = request.stream.read(256 * 1024 + 1)
            if len(raw) > 256 * 1024:
                return jsonify(ok=False, error="批次请求过大"), 413
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("请提交批次操作")
            action = data.get("action")
            if action == "preview":
                rows = preview(data, catalog())
                result = public(dict(batch=uuid4().hex, revision=match.digest(rows), status="preview",
                                     stamp=int(time.time()), rows=rows))
            elif action in ("apply", "resume", "undo"):
                result = mutate(data)
            else:
                raise ValueError("未知批次操作")
        return jsonify(ok=True, **result), 200, {"Cache-Control": "no-store"}
    except match.Conflict as exc:
        return jsonify(ok=False, error=str(exc)), 409
    except (ValueError, TypeError) as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except (OSError, sqlite3.Error):
        return jsonify(ok=False, error="书库读写中断。可重开批次继续或撤销已写字段。"), 503
