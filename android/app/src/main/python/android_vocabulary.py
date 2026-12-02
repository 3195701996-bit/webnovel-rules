"""The offline reader and the embedded HTTP reader share one personal card store."""
import json
from pathlib import Path

from android_excerpt_topics import _book
from engine import vocabulary
from engine.txt_catalog import catalog_change


def perform(root, action, raw):
    data = json.loads(raw)
    if action == "list":
        value = vocabulary.listing(root, book=data["book"], due_only=data["due"], page=data["page"])
    elif action == "remove":
        vocabulary.remove(root, data["id"], data["version"])
        value = {"ok": True}
    elif action == "review":
        value = vocabulary.grade(root, data["id"], data["result"], data["version"])
    elif action in ("save", "original"):
        card = vocabulary.get(root, data["id"]) if action == "original" else None
        key = card["book_key"] if card else data["book"]
        if not key or key.startswith(".") or Path(key).name != key:
            raise ValueError("本地作品标识无效")
        directory = Path(root) / "books" / key
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("本地原书已移除，收藏时的原句仍可复习")
        with catalog_change(directory):
            book = _book(directory)
            if card:
                value = vocabulary.original(card, directory, book)
            else:
                _, created = vocabulary.remember(root, directory, book, data["anchor"])
                value = {"created": created}
    else:
        raise ValueError("未知的生词操作")
    return json.dumps(value, ensure_ascii=False)
