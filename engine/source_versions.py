"""Keep a novel source's stable identity and its local chain of rule revisions."""
import hashlib
import json
import re
import uuid
from pathlib import Path

from . import source_mgr as mgr
from .app_utils import now_iso

REVISION = "_rule_revision"


class Conflict(ValueError):
    pass


def rules(src):
    return {k: v for k, v in mgr._rule_content(src).items() if k not in ("uid", REVISION)}


def digest(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _history(uid, revision):
    if not (mgr._safe_uid(uid) and isinstance(revision, str) and re.fullmatch("[0-9a-f]{32}", revision)):
        return None
    path = Path(mgr.SOURCES_DIR, ".rule-history", uid, revision + ".json")
    if not path.resolve().is_relative_to(Path(mgr.SOURCES_DIR).resolve()):
        raise ValueError("历史版本路径越界")
    return path


def available(src):
    path = _history(src.get("uid"), src.get(REVISION))
    return src[REVISION] if path and path.is_file() else ""


def write(path, uid, old, candidate, validation=None, *, rollback=False):
    """Caller holds the source write lock and has rechecked the existing file."""
    path = Path(path)
    if path.resolve().parent != Path(mgr.SOURCES_DIR).resolve():
        raise ValueError("书源路径越界")
    revision = old.get(REVISION)
    if rollback:
        previous = _history(uid, revision)
        if previous is None or not previous.is_file():
            raise Conflict("此规则没有可撤回的更新")
        record = json.loads(previous.read_text(encoding="utf-8"))
        if record.get("replaces") != digest(rules(old)):
            raise Conflict("本机规则已更改，请先核对")
        candidate = record["rule"]
        revision = record.get("parent")
    elif old and rules(old) != rules(candidate):
        # Only the atomic source replacement makes a written revision reachable.
        revision = uuid.uuid4().hex
        mgr._atomic_write(_history(uid, revision), {"rule": rules(old), "parent": old.get(REVISION),
                          "replaces": digest(rules(candidate))})
    enabled = old.get("enabled", True) if old else candidate.get("enabled", True)
    installed = dict(rules(candidate), uid=uid, enabled=enabled,
                     imported_at=old.get("imported_at") or candidate.get("imported_at") or now_iso())
    if revision:
        installed[REVISION] = revision
    if validation:
        installed.update(valid=bool(validation["ok"]), valid_error=validation.get("error", ""),
                         valid_tested_at=validation.get("tested_at", ""))
    mgr._atomic_write(path, installed)
    mgr.clear_removed([path.name])
    mgr.invalidate_sources_cache()


def rollback_uid(uid, revision):
    with mgr._WRITE_LOCK:
        hits = mgr._source_files_with_uid(uid)
        if len(hits) != 1:
            raise Conflict("书源已移除或存在重复配置，请重新查看")
        path, old = hits[0]
        if not revision or old.get(REVISION) != revision:
            raise Conflict("规则版本已更改，请重新查看")
        write(path, uid, old, {}, rollback=True)
