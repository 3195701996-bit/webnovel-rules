"""Project the downloaded chapter for the native reader while the service is stopped."""
import json
from pathlib import Path

from engine.novel_speech_segments import for_chapter
from engine.novel_metadata import overlay_metadata


def read(root, book_key, url, revision):
    if not book_key or book_key.startswith(".") or Path(book_key).name != book_key:
        raise ValueError("本地版本标识无效")
    directory = Path(root) / book_key
    state = directory / "_state.json"
    if directory.is_symlink() or state.is_symlink() or not state.is_file():
        raise ValueError("本地版本已移除")
    saved = json.loads(state.read_text(encoding="utf-8"))
    return json.dumps(for_chapter(directory, overlay_metadata(str(state), saved), url, revision), ensure_ascii=False)
