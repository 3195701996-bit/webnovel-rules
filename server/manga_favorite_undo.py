"""Short-lived undo receipts in the serving engine. Only favorite membership owns these sidecars."""
import json
import logging
import threading
from dataclasses import dataclass
from time import monotonic, time
from uuid import uuid4

from engine.app_utils import InvalidProgressStore, atomic_write, update_json

from . import manga_auto_download, manga_inbox

WINDOW = 15


class UndoError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class _Absent(Exception):
    pass


@dataclass
class Receipt:
    identity: tuple
    deadline: float
    rows: dict
    files: dict

    def supersede(self):
        self.rows.clear()
        self.files.clear()


# Each entry belongs to one removal, including when the same work is removed twice.
# All access takes the existing policy lock before the favorites JSON write lock.
_receipts = {}
_timer = None


def _sweep():
    global _timer
    with manga_auto_download.lock:
        now = monotonic()
        for token in list(_receipts):
            if _receipts[token].deadline <= now:
                del _receipts[token]
        _timer = None
        if _receipts:
            _start_timer()


def _start_timer():
    global _timer
    if _timer is None:
        timer = threading.Timer(WINDOW, _sweep)
        timer.daemon = True
        timer.start()
        _timer = timer


def validate_favorites(data):
    if not isinstance(data, dict) or any(":" not in key or not isinstance(row, dict) for key, row in data.items()):
        raise InvalidProgressStore("漫画收藏记录格式异常")


def _unlink(paths):
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            # Once detached, a subscription UUID is never adopted by a fresh follow.
            logging.getLogger(__name__).warning("无法清理已移出的漫画订阅记录", exc_info=True)


def remove(favorites_file, source, cid, identity_rows, *, undo):
    identity = (favorites_file, source, cid)
    rows, files = {}, {}

    def detach(store):
        validate_favorites(store)
        rows.update(identity_rows(store, source, cid))
        if not rows:
            raise _Absent
        for key, row in rows.items():
            sub = row.get("inbox_subscription")
            if sub:
                snapshot = manga_inbox.snapshot_path(favorites_file, source, cid, sub)
                for path in (snapshot, manga_auto_download.policy_path(snapshot)):
                    if path in files:
                        continue
                    files[path] = None
                    if undo:
                        # Save all fields (including old formats and pending auto-downloads)
                        # before committing removal. A read failure leaves membership intact.
                        try:
                            if path.is_symlink():
                                raise ValueError("收藏订阅文件异常")
                            with path.open(encoding="utf-8") as stream:
                                files[path] = json.load(stream)
                            if not isinstance(files[path], dict):
                                raise InvalidProgressStore("收藏订阅记录异常")
                        except FileNotFoundError:
                            pass
            del store[key]
        return store

    with manga_auto_download.lock:
        if undo:
            _start_timer()
        try:
            update_json(favorites_file, detach, {}, require_mapping=True)
        except _Absent:
            return {"ok": True, "removed": False} if undo else {"ok": True}
        for receipt in _receipts.values():
            if receipt.identity == identity:
                receipt.supersede()
        _unlink(files)
        if not undo:
            return {"ok": True}
        token = uuid4().hex
        _receipts[token] = Receipt(identity, monotonic() + WINDOW, rows, files)
        return {"ok": True, "removed": True, "undo_token": token, "expires_at": time() + WINDOW,
                "undo_seconds": WINDOW}


def restore(favorites_file, source, cid, identity_rows, token):
    with manga_auto_download.lock:
        receipt = _receipts.get(token)
        if receipt is None or receipt.identity != (favorites_file, source, cid) or receipt.deadline <= monotonic():
            raise UndoError(410, "撤销期限已过或凭据已失效，请刷新收藏。")

        written = []

        def attach(store):
            validate_favorites(store)
            if receipt.deadline <= monotonic():
                raise UndoError(410, "撤销期限已过，请刷新收藏。")
            if not receipt.rows or identity_rows(store, source, cid):
                receipt.supersede()
                raise UndoError(409, "这部漫画的收藏已变更，请刷新查看。")
            # Publish membership last: a failed write can never enable a partial policy.
            for path, data in receipt.files.items():
                if data is not None:
                    atomic_write(path, data)
                    written.append(path)
            store.update(receipt.rows)
            return store

        try:
            update_json(favorites_file, attach, {}, require_mapping=True)
        except Exception:
            _unlink(written)
            raise
        del _receipts[token]
        return {"ok": True, "restored": True}
