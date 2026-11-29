"""Local illustration filenames are content-addressed and scoped to one book."""
from pathlib import Path
import re


ASSET_NAME = re.compile(r'[0-9a-f]{64}\.(png|jpg|gif|webp)')
MEDIA_TYPES = {'png': 'image/png', 'jpg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp'}


def asset_path(book_dir, filename):
    if not isinstance(filename, str) or not ASSET_NAME.fullmatch(filename):
        raise ValueError('本地插图标识无效')
    root = Path(book_dir).resolve() / 'assets'
    path = root / filename
    if path.resolve().parent != root:
        raise ValueError('本地插图路径异常')
    return path
