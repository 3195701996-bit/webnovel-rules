"""Preview third-party source catalogs and apply one reviewed novel rule at a time."""
import json
import re
import threading
import uuid
from pathlib import Path

from . import config, opds, source_mgr, source_verify
from .adapters import supports_search
from .app_utils import atomic_write, now_iso
from . import source_versions as versions
from .source_versions import Conflict, digest as _digest, rules as _rules

PRESETS = [
    {"name": "XIU2 小说书源", "url": "https://raw.githubusercontent.com/XIU2/Yuedu/master/shuyuan"},
    {"name": "Venera 漫画源索引", "url": "https://raw.githubusercontent.com/venera-app/venera-configs/main/index.json"},
]
_LOCK = threading.RLock()


def _snapshot_path(key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("来源仓库编号无效")
    return Path(config.DATA_DIR, "source_repositories", key + ".json")


def snapshots():
    directory = Path(config.DATA_DIR, "source_repositories")
    return sorted(({"id": p.stem, "url": snap["url"], "count": len(snap["items"]),
                    "checked": snap["checked"]} for p in directory.glob("*.json")
                   for snap in [_read(p)] if snap), key=lambda s: s["url"])


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def refresh(url):
    url = opds.address("", url)
    if not url or len(url) > 4096:
        raise ValueError("请输入公网 JSON 书源仓库地址")
    key = _digest(url)
    path = _snapshot_path(key)
    before = (_read(path) or {}).get("generation")
    with opds.resource(url, 5 << 20, 25) as (_, _, file):
        try:
            data = json.load(file)
        except (ValueError, UnicodeError, RecursionError):
            raise ValueError("仓库未返回有效 JSON，请使用原始文件地址") from None
    if isinstance(data, dict):
        data = next((data[k] for k in ("sources", "data", "items")
                     if isinstance(data.get(k), list)), [data])
    if not isinstance(data, list) or len(data) > 2500:
        raise ValueError("需要含 2500 项以内的书源清单")
    if data and not any(isinstance(r, dict) and any(k in r for k in
                        ("bookSourceUrl", "fileName", "apk")) for r in data):
        raise ValueError("无法识别仓库格式")
    snapshot = {"generation": uuid.uuid4().hex, "checked": now_iso(), "url": url, "items": data}
    with _LOCK:
        latest = _read(path) or {}
        if latest.get("generation") != before:
            raise Conflict("仓库刚被修改，请重新打开")
        if latest.get("checks"):
            keys = {_digest(item) for item in data}
            snapshot["checks"] = {k: v for k, v in latest["checks"].items() if k in keys}
        atomic_write(path, snapshot)
    return describe(key, snapshot)


def forget(key):
    with _LOCK:
        _snapshot_path(key).unlink(missing_ok=True)


def _catalog_indices():
    by_url, by_uid = {}, {}
    for filename, rule in source_mgr.load_all_with_files():
        if not isinstance(rule, dict):
            continue
        uid = rule.get("uid") or filename[:-5]
        pair = (filename, dict(rule, uid=uid))
        by_uid.setdefault(uid, []).append(pair)
        by_url.setdefault(str(rule.get("bookSourceUrl", "")).rstrip("/"), []).append(pair)
    return by_url, by_uid


def _row(raw, index, indices):
    rule = raw if isinstance(raw, dict) else {}
    url = rule.get("bookSourceUrl")
    title = rule.get("bookSourceName") or rule.get("name") or f"条目 {index + 1}"
    row = {"index": index, "name": str(title), "language": str(rule.get("lang") or
           rule.get("language") or "未声明"), "state": "unsupported", "expected": "", "uid": "",
           "format": "未知格式", "note": "未识别此条目"}
    if isinstance(rule.get("fileName"), str) and rule["fileName"].endswith(".js"):
        return dict(row, format="Venera JavaScript", note="需要 Venera 插件运行时")
    if isinstance(rule.get("apk"), str):
        return dict(row, format="Android 扩展 APK", note="需要对应的扩展宿主")
    if not isinstance(url, str) or not opds.address("", url):
        return row
    row.update(format="Legado 小说规则", url=url)
    if any(not isinstance(rule.get(k) or {}, dict) for k in
           ("ruleSearch", "ruleBookInfo", "ruleToc", "ruleContent")):
        return dict(row, note="此版本的规则结构需要转换")
    js, reason = source_verify.needs_js(rule)
    if js:
        return dict(row, note=reason)
    if rule.get("bookSourceType", 0) not in (0, "0", None):
        return dict(row, note="此清单项声明为非小说来源")
    if rule.get("uid") is not None and not isinstance(rule["uid"], str):
        return dict(row, note="来源编号格式有误")
    if rule.get("searchUrl") and not isinstance(rule["searchUrl"], str):
        return dict(row, note="搜索入口格式有误")
    if not supports_search(rule):
        return dict(row, note="没有可验证的搜索入口")
    by_url, by_uid = indices
    uid = source_mgr._safe_uid(rule.get("uid"))
    matches = by_uid.get(uid, []) if uid else []
    by_address = by_url.get(url.rstrip("/"), [])
    if not matches:
        matches = by_address
    if len(matches) > 1 or (matches and (matches != by_address or
            len(by_uid.get(matches[0][1]["uid"], [])) != 1)):
        return dict(row, note="本机存在来源身份冲突，请先核对书源管理中的配置")
    if matches:
        _, installed = matches[0]
        uid = installed["uid"]
        if not source_mgr._safe_uid(uid):
            return dict(row, note="已有来源编号需要人工核对")
        local = _rules(installed)
        incoming = _rules(rule)
        expected = _digest(local)
        same = local == incoming
        return dict(row, uid=uid, expected=expected, state="installed" if same else "update",
                    note="已安装此规则" if same else "规则有变化",
                    fields=sorted(k for k in local.keys() | incoming.keys()
                                  if k not in local or k not in incoming or local[k] != incoming[k]),
                    rollback=bool(versions.available(installed)))
    uid = uid or ("repo_" + _digest(url.rstrip("/"))[:24])
    if uid in by_uid or Path(source_mgr._source_path(uid)).exists():
        return dict(row, note="来源编号已被其他配置使用")
    return dict(row, uid=uid, state="new", note="可安装")


def describe(key, snapshot=None):
    snapshot = snapshot or _read(_snapshot_path(key))
    if snapshot is None:
        raise FileNotFoundError
    indices = _catalog_indices()
    rows = []
    checks = snapshot.get("checks") or {}
    for index, item in enumerate(snapshot["items"]):
        row = _row(item, index, indices)
        if checks and (report := checks.get(_digest(item))):
            row["last_sample"] = report
        rows.append(row)
    return {k: snapshot[k] for k in ("url", "generation", "checked")} | {"id": key, "items": rows}


def act(key, generation, index, expected, action):
    with _LOCK, source_mgr._WRITE_LOCK:
        snapshot = _read(_snapshot_path(key))
        if snapshot is None or generation != snapshot["generation"]:
            raise Conflict("仓库已更新，请重新打开后选择")
        if type(index) is not int or not 0 <= index < len(snapshot["items"]):
            raise ValueError("请选择仓库中的书源")
        rule = snapshot["items"][index]
        indices = _catalog_indices()
        row = _row(rule, index, indices)
        if row["state"] == "unsupported":
            raise ValueError(row["note"])
        if row["expected"] != expected:
            raise Conflict("本机规则已变化，请重新查看")
        uid = row["uid"]
        candidate = dict(rule, uid=uid)
        if action in ("install", "rollback"):
            if action == "install" and row["state"] == "installed":
                return {"message": "已安装此规则"}
            existing = indices[1].get(uid, [])
            path, old = existing[0] if existing else (uid + ".json", {})
            dest = Path(source_mgr.SOURCES_DIR, path)
            versions.write(dest, uid, old, candidate, rollback=action == "rollback")
            return {"message": "已撤回本次更新" if action == "rollback" else
                    ("已更新所选书源" if old else "已安装所选书源")}
        if action not in ("impact", "sample"):
            raise ValueError("未知的书源操作")
    if action == "impact":
        from server.state import _scan_books
        books = [b for b in _scan_books() if b["source_uid"] == uid]
        return {"impact": {"books": len(books), "chapters": sum(b["done"] for b in books),
                           "names": [b["name"] for b in books]}}
    report = source_verify.verify_one(candidate)
    with _LOCK:
        path = _snapshot_path(key)
        current = _read(path)
        if current and generation == current["generation"]:
            current.setdefault("checks", {})[_digest(rule)] = report
            atomic_write(path, current)
    return {"sample": report}
