"""Read only the metadata and individual annotation revisions approved by the owner."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from engine import novel_annotations as marks
from engine.novel_locations import LocationError
from server import state


@dataclass(frozen=True)
class Edition:
    directory: Path
    id: str
    title: str
    author: str
    kind: str

    def metadata(self):
        return dict(edition=self.id, title=self.title, author=self.author, kind=self.kind)


def regular(path):
    return not path.is_symlink() and path.is_file()


def novel(directory):
    path = directory / "_state.json"
    if directory.is_symlink() or not regular(path) or (directory / "_metadata.json").is_symlink():
        return None, None
    data = state.load_book_state(str(path), include_catalog=False)
    if not isinstance(data, dict) or not isinstance(data.get("chapters"), list) or not data["chapters"]:
        return None, None
    book = data.get("book")
    if not isinstance(book, dict) or not all(isinstance(book.get(k), str) and book[k] for k in ("source_uid", "book_url")):
        return None, None
    imported = data.get("local_import")
    if imported is not None:
        if (not isinstance(imported, dict) or imported.get("format") not in ("txt", "epub")
                or not re.fullmatch(r"[0-9a-f]{64}", str(imported.get("sha256")))
                or directory.name != "local_" + imported["sha256"]):
            return None, None
        kind = imported["format"].upper()
    else:
        kind = "来源小说"
    return Edition(directory, marks.edition_id(directory.name, data), str(book.get("name") or "未命名"),
                   str(book.get("author") or ""), kind), data


def comic(directory):
    info = directory / "_info.json"
    if (directory.is_symlink() or directory.parent.is_symlink() or not regular(info)
            or not regular(directory / "original.cbz") or not regular(directory / ".registered")
            or not re.fullmatch(r"[0-9a-f]{64}", directory.name)):
        return None
    data = json.loads(info.read_bytes())
    if not isinstance(data, dict) or data.get("comic_id") != directory.name or data.get("source") != "local_cbz":
        return None
    ident = hashlib.sha256(("local_cbz/" + directory.name).encode()).hexdigest()
    return Edition(directory, ident, str(data.get("title") or "未命名"), "", "CBZ")


def library():
    editions = {}
    for root, is_comic in ((Path(state.BOOKS_DIR), False), (Path(state.MANGA_DOWNLOADS_DIR) / "local_cbz", True)):
        if root.is_symlink() or not root.is_dir():
            continue
        for directory in root.iterdir():
            if directory.name.startswith(".") or directory.is_symlink() or not directory.is_dir():
                continue
            try:
                row = comic(directory) if is_comic else novel(directory)[0]
            except (ValueError, OSError):
                continue
            if row:
                editions[row.id] = row
    return editions


def current(row):
    root = Path(state.MANGA_DOWNLOADS_DIR) / "local_cbz" if row.kind == "CBZ" else Path(state.BOOKS_DIR)
    if row.directory.parent.absolute() != root.absolute() or root.is_symlink():
        return None, None
    if row.kind == "CBZ":
        live, data = comic(row.directory), None
    else:
        live, data = novel(row.directory)
    return (live, data) if live and live.id == row.id else (None, None)


def choices(row):
    _, data = current(row)
    if data:
        yield from marks.iter_items(row.directory, data)


@dataclass(frozen=True)
class Permission:
    book: Edition
    # (id, revision, label shown to the owner). No unseen revision inherits consent.
    notes: tuple


def run_tool(scope, name, arguments):
    if name not in ("search_library", "read_notes") or not isinstance(arguments, dict):
        raise ValueError("工具或参数无效")
    allowed = {"query"} if name == "search_library" else {"edition", "query"}
    query = arguments.get("query", "")
    if arguments.keys() - allowed or not isinstance(query, str) or len(query) > 200:
        raise ValueError("查询参数无效")
    query = query.strip().casefold()
    if name == "search_library":
        results = []
        for permission in scope:
            row, _ = current(permission.book)
            book = permission.book
            if row and (query in book.title.casefold() or query in book.author.casefold()):
                results.append(book.metadata())
        return results
    edition = arguments.get("edition")
    if not isinstance(edition, str):
        raise ValueError("请选择授权版本")
    permission = next((p for p in scope if p.book.id == edition), None)
    if not permission or not permission.notes:
        return []
    row, data = current(permission.book)
    if not row or not data:
        return []
    results = []
    for ident, revision, _ in permission.notes:
        try:
            item = marks.get_item(row.directory, data, ident)
        except LocationError as exc:
            if exc.status != 404:
                raise
            continue
        if item["revision"] == revision and any(query in item[k].casefold() for k in ("title", "quote", "note")):
            results.append(dict(edition=edition, chapter=item["title"], quote=item["quote"], note=item["note"]))
    return results
