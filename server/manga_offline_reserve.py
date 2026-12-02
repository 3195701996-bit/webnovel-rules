"""Personal per-work offline reading window, stored next to other local reading policies."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock

from engine.app_utils import atomic_write

lock = RLock()


def policy_file(root, source, work):
    key = sha256(json.dumps([source, work], ensure_ascii=False).encode()).hexdigest()
    return Path(root) / "offline_reserve" / (key + ".json")


def read(path):
    try:
        with path.open(encoding="utf-8") as stream:
            record = json.load(stream)
    except FileNotFoundError:
        return None
    if (not isinstance(record, dict) or not isinstance(record.get("requested"), list)
            or len(record["requested"]) > 2 or not all(isinstance(x, str) and x for x in record["requested"])
            or not isinstance(record.get("state"), str)):
        raise ValueError("无法读取离线备读设置")
    return record


def save(path, requested, state):
    record = {"requested": list(requested), "state": state}
    atomic_write(path, record)
    return record


def successors(catalog, current, proposed):
    """A changed or ambiguous catalog requires redisplay before a download is admitted."""
    ids = [str(row.get("id") or "") for row in catalog]
    counts = Counter(ids)
    if counts[current] != 1:
        return None
    pos = ids.index(current) + 1
    actual = ids[pos:pos + 2]
    if actual != proposed or any(not ident or counts[ident] != 1 for ident in actual):
        return None
    return actual
