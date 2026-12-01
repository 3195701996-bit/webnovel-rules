"""Read local editions and restored extracts without starting a service or adopting a backup."""
import json
from pathlib import Path

from engine import annotation_archive as archive
from engine import annotation_topics, novel_annotations as marks
from engine.novel_metadata import overlay_metadata


def _book(directory):
    state_file = directory / "_state.json"
    if directory.is_symlink() or state_file.is_symlink() or not state_file.is_file():
        raise ValueError("原版本已移除")
    state = json.loads(state_file.read_text(encoding="utf-8"))
    if not isinstance(state.get("chapters"), list):
        raise ValueError("原版本目录不可用")
    return overlay_metadata(str(state_file), state)


def _has_backup(directory, state):
    edition = marks.edition_id(directory.name, state)
    return (directory.parent.parent / archive.FOLDER / (edition + ".json")).is_file()


def page(root, tag, number):
    def books():
        shelf = Path(root)
        if not shelf.is_dir():
            return
        restored = (shelf.parent / archive.FOLDER).is_dir()
        for directory in sorted(shelf.iterdir()):
            if directory.name.startswith(".") or directory.is_symlink() or not directory.is_dir():
                continue
            has_store = (directory / marks.STORE).is_file()
            if not has_store and not (restored and (directory / "_state.json").is_file()):
                continue
            state = _book(directory)
            if restored and _has_backup(directory, state):
                rows = ({k: v for k, v in row.items() if k not in ("before", "after")}
                        for row in archive.snapshot(directory, state)["items"])
            else:
                rows = marks.iter_items(directory, state)
            yield directory.name, (state.get("book") or {}).get("name") or "未命名作品", rows
    return json.dumps(annotation_topics.catalog(books(), tag or None, number), ensure_ascii=False)


def original(root, key, ident, revision):
    if not key or key.startswith(".") or Path(key).name != key:
        raise ValueError("原版本标识无效")
    directory = Path(root) / key
    state = _book(directory)
    if _has_backup(directory, state):
        row = next((r for r in archive.snapshot(directory, state)["items"] if r["id"] == ident), None)
        if row is None:
            raise ValueError("该版本没有这条摘录")
    else:
        row = marks.get_item(directory, state, ident)
    if row["revision"] != revision:
        raise ValueError("摘录已变化，请返回刷新")
    chapter, text = marks._paragraphs(directory, state["chapters"], row["url"])
    start, end = row["start"], row["end"]
    if chapter["revision"] != row["chapter_revision"]:
        if "before" in row:
            start, end = text.relocate(row["quote"], row["before"], row["after"])
        else:
            location = marks.resolve(directory, state, ident)
            if location["revision"] != chapter["revision"]:
                raise ValueError("章节已变化，请重新核对")
            start, end = location["start"], location["end"]
    if not text.selectable(start, end) or text.text[text.offset(start):text.offset(end)] != row["quote"]:
        raise ValueError("无法确认原文选区，请重新核对")
    return json.dumps(dict(chapter=chapter, location=dict(start=start, end=end, quote=row["quote"])), ensure_ascii=False)
