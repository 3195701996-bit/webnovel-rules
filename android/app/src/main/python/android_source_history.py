import json

from android_local_edition import directory_in
from engine.source_chapter_history import perform


def request(root, key, raw):
    return json.dumps(perform(directory_in(root, key), json.loads(raw)), ensure_ascii=False)
