"""Read the same edition-local cover used by EPUB export, without fetching artwork."""
import json
from pathlib import Path

from engine.epub_assets import asset_path
from engine.novel_cover import MAX_BYTES
from engine.novel_metadata import overlay_metadata
from engine import reader_export

# The Android asset bundle may precede the shared helper's public name.
local_book_cover = getattr(reader_export, "local_book_cover", None) or reader_export._export_cover


def read(root, key):
    if not key or key.startswith(".") or Path(key).name != key:
        return b""
    shelf = Path(root) / "books"
    directory = shelf / key
    state = directory / "_state.json"
    if shelf.is_symlink() or directory.is_symlink() or state.is_symlink() or not state.is_file():
        return b""
    data = json.loads(state.read_bytes())
    book = overlay_metadata(state, data)["book"]
    if book.get("epub_cover"):
        asset = asset_path(directory, book["epub_cover"])
        if asset.parent.is_symlink() or asset.is_symlink() or asset.stat().st_size > MAX_BYTES:
            return b""
    _, image, _ = local_book_cover(directory, book, data.get("local_import") or {})
    return image
