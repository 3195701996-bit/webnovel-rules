"""The offline reader and the embedded HTTP reader share one personal card store."""
import json

from android_local_edition import directory_in, load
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
        directory = directory_in(root, key)
        with catalog_change(directory):
            book = load(directory)
            if card:
                value = vocabulary.original(card, directory, book)
            else:
                _, created = vocabulary.remember(root, directory, book, data["anchor"])
                value = {"created": created}
    else:
        raise ValueError("未知的生词操作")
    return json.dumps(value, ensure_ascii=False)
