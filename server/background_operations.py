"""Progress of the most recent shelf checks and confirmed desktop restores."""
from collections import OrderedDict
from contextlib import contextmanager
from threading import Lock
from uuid import uuid4

from flask import jsonify

_restore_lock = Lock()
_restores = OrderedDict()


@contextmanager
def restoring(describe_error):
    key = uuid4().hex
    row = dict(id=key, label="备份恢复", state="running", step="等待读取恢复点",
               done=0, total=None, unit="个文件", failed=0, current=[])
    with _restore_lock:
        _restores[key] = row

    def report(step, done=0, total=None):
        with _restore_lock:
            row.update(step=step, done=done, total=total)

    try:
        yield report
    except BaseException as exc:
        message = "恢复中断，待读取书库时核对事务"
        if isinstance(exc, Exception):
            message = getattr(exc, "description", None) or describe_error(exc)
        with _restore_lock:
            row.update(state="failed", step=message, total=None, done=0)
        raise
    else:
        with _restore_lock:
            row.update(state="completed", step="恢复已提交")
    finally:
        with _restore_lock:
            completed = [k for k, item in _restores.items() if item["state"] != "running"]
            for old in completed[:-5]:
                del _restores[old]


def shelf_row(key, label, running, done, total, failed, current, error):
    if running:
        status = "running"
        step = "正在整理待检查的作品" if total is None else "正在检查作品目录"
    elif error or failed or done != total:
        status = "failed"
        step = error or ("部分作品检查失败" if done == total else "检查中断，有作品未核对")
    else:
        status = "completed"
        step = "没有需要检查的作品" if total == 0 else "作品检查结束"
    return dict(id=key, label=label, state=status, step=step, done=done, total=total,
                unit="部", failed=failed, current=current)


def listing():
    from server import manga_api, state

    rows = []
    with state._manga_check_lock:
        book = state._manga_check_state
        if book.get("batch_id"):
            rows.append(shelf_row(book["batch_id"], "漫画书库刷新", book["running"], len(book["results"]),
                                  book["total"] if book.get("enumerated") else None,
                                  book.get("failed", 0), list(state._manga_check_current.values()),
                                  book.get("error")))
    with manga_api._manga_favorites_check_lock:
        fav = manga_api._manga_favorites_check_state
        if fav["started_at"]:
            current = [fav["current"]] if fav.get("current") else []
            # The polling API counts every unstarted favorite as failed on a thread-start error.
            # The operations view counts failures among works actually checked.
            checked_failures = min(fav["checked"], fav["failed"])
            rows.append(shelf_row("favorites-" + str(manga_api._manga_favorites_check_generation),
                                  "漫画收藏检查", fav["running"], fav["checked"], fav["total"], checked_failures,
                                  current, fav.get("error")))
    with _restore_lock:
        rows.extend(dict(row) for row in reversed(_restores.values()))
    response = jsonify(operations=rows)
    response.cache_control.no_store = True
    return response
