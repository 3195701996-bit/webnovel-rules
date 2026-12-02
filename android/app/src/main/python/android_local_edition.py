"""Read one edition from the private offline library."""
import json
from pathlib import Path

from engine.novel_metadata import overlay_metadata


def directory_in(root, key):
    if not key or key.startswith(".") or Path(key).name != key:
        raise ValueError("本地作品标识无效")
    directory = Path(root) / "books" / key
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("本地原书已移除")
    return directory


def load(directory):
    state_file = directory / "_state.json"
    if directory.is_symlink() or state_file.is_symlink() or not state_file.is_file():
        raise ValueError("原版本已移除")
    state = json.loads(state_file.read_text(encoding="utf-8"))
    if not isinstance(state.get("chapters"), list):
        raise ValueError("原版本目录不可用")
    return overlay_metadata(str(state_file), state)
