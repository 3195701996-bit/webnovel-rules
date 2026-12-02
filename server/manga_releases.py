"""Per-work MangaDex tracking. The reader always retains the original release IDs."""
import json
import re
import uuid
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from engine.app_utils import update_json


def defaults():
    return {"language": "", "group_id": "", "allow_fallback": False}


def preference(data):
    if not isinstance(data, dict) or set(data) != set(defaults()):
        raise ValueError("请选择语言、翻译组和替代方式")
    lang, group, fallback = data["language"], data["group_id"], data["allow_fallback"]
    if (not isinstance(lang, str) or not re.fullmatch(r"(?:[a-z]{2,3}(?:-[a-z0-9]{2,8})*)?", lang)
            or not isinstance(group, str) or not re.fullmatch(r"[A-Za-z0-9_-]{0,128}", group)
            or type(fallback) is not bool or (group and not lang)):
        raise ValueError("译本偏好格式无效")
    return {"language": lang, "group_id": group, "allow_fallback": bool(group and fallback)}


FILE = "_release_preferences.json"


def validate_store(records):
    if not isinstance(records, dict):
        raise ValueError("译本偏好记录无效")
    for cid, record in records.items():
        if (not isinstance(cid, str) or not cid or not isinstance(record, dict)
                or not isinstance(record.get("revision"), str)
                or not re.fullmatch(r"[0-9a-f]{32}", record["revision"])):
            raise ValueError("无法读取译本偏好")
        preference(record.get("preference"))
    return records


@lru_cache(maxsize=4)
def _records(path, version):
    return validate_store(json.loads(path.read_text(encoding="utf-8")))


def read(favorites_file, source, cid):
    if source == "mangadex":
        path = Path(favorites_file).with_name(FILE)
        try:
            stat = path.stat()
            record = _records(path, (stat.st_ino, stat.st_mtime_ns, stat.st_size)).get(cid)
        except FileNotFoundError:
            record = None
        if record:
            return dict(record["preference"]), record["revision"]
    return defaults(), ""


def write(favorites_file, cid, value):
    revision = uuid.uuid4().hex
    def replace(records):
        validate_store(records)
        records[cid] = {"preference": value, "revision": revision}
        return records
    update_json(str(Path(favorites_file).with_name(FILE)), replace, {}, require_mapping=True)
    return revision


def options(chapters):
    languages = {}
    for row in chapters:
        release = row.get("release") or {}
        lang = release.get("language")
        if not lang:
            continue
        groups = languages.setdefault(lang, {})
        for group in release.get("groups") or []:
            if group.get("id"):
                key = group["id"]
                groups[key] = group.get("name") or groups.get(key, "")
    return [{"id": lang, "groups": [{"id": key, "name": name}
                                    for key, name in sorted(groups.items(), key=lambda g: (g[1], g[0]))]}
            for lang, groups in sorted(languages.items())]


def _number(value):
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        whole, _, fraction = value.partition(".")
        return (whole.lstrip("0") or "0") + ("." + fraction.rstrip("0") if fraction.rstrip("0") else "")
    return value


def select(chapters, pref):
    """Pick one real release per numbered chapter. Unnumbered releases have no shared identity."""
    if not pref["language"]:
        return chapters
    selected = {}
    for row in chapters:
        release = row.get("release") or {}
        if release.get("language") != pref["language"]:
            continue
        matching = not pref["group_id"] or any(
            group.get("id") == pref["group_id"] for group in release.get("groups") or [])
        if not matching and not pref["allow_fallback"]:
            continue
        number = str(release.get("chapter") or "").strip()
        key = ([_number(str(release.get("volume") or "").strip()), _number(number)]
               if number else [row["id"]])
        slot = json.dumps(key, ensure_ascii=False, separators=(",", ":"))
        try:
            published = datetime.fromisoformat(release["published_at"].replace("Z", "+00:00"))
            timestamp = published.timestamp() if published.tzinfo else float("inf")
        except (KeyError, ValueError, AttributeError, OverflowError):
            timestamp = float("inf")
        rank = (not matching, timestamp, row["id"])
        if slot not in selected or rank < selected[slot][0]:
            selected[slot] = rank, dict(row, release_slot=slot)
    return [row for _, row in selected.values()]
