"""Local illustration filenames are content-addressed and scoped to one book."""
import hashlib
from io import BytesIO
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


def raster_info(data, member):
    from PIL import Image

    try:
        with Image.open(BytesIO(data), formats=('PNG', 'JPEG', 'GIF', 'WEBP')) as picture:
            width, height = picture.size
            if width * height > 64_000_000:
                raise ValueError(f'插图分辨率过大：{member}')
            ext = 'jpg' if picture.format == 'JPEG' else picture.format.lower()
            picture.verify()
        # Some decoders verify only the header until pixels are requested.
        with Image.open(BytesIO(data)) as picture:
            picture.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f'插图格式暂未支持或文件已损坏：{member}') from exc
    return hashlib.sha256(data).hexdigest() + '.' + ext, width, height
