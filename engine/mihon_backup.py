"""Read library records from Mihon's gzip/protobuf backup. Other messages stay opaque."""

import gzip
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from struct import error as StructError
from zlib import error as ZlibError

MAX_UPLOAD = 32 << 20
MAX_CONTENT = 96 << 20


def _number(buf, offset):
    value = 0
    for shift in range(0, 64, 7):
        if offset >= len(buf):
            break
        byte = buf[offset]
        offset += 1
        if shift == 63 and byte > 1:
            break
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
    raise ValueError("备份中的数字不完整")


def _fields(buf, wanted):
    offset = 0
    while offset < len(buf):
        tag, offset = _number(buf, offset)
        field, wire = tag >> 3, tag & 7
        if not 0 < field < 1 << 29:
            raise ValueError("备份字段无效")
        if wire == 0:
            item, offset = _number(buf, offset)
        elif wire in (1, 2, 5):
            size = 8 if wire == 1 else 4
            if wire == 2:
                size, offset = _number(buf, offset)
            end = offset + size
            if end > len(buf):
                raise ValueError("备份字段被截断")
            item = buf[offset:end]
            offset = end
        else:
            raise ValueError("暂不支持此备份编码")
        if field in wanted:
            allowed = wanted[field]
            if wire not in allowed:
                raise ValueError("备份字段类型不符")
            yield field, item


def _message(buf, schema):
    return dict(_fields(buf, schema))


def _text(buf):
    if len(buf) > 32768:
        raise ValueError("备份中的书名或地址过长")
    return bytes(buf).decode("utf-8").strip()


@dataclass(frozen=True)
class Chapter:
    url: str
    name: str
    read: bool
    last_page: int


@dataclass
class Work:
    source: int
    url: str
    title: str
    favorite: bool
    categories: list
    chapters: list
    history: dict


def _work(buf):
    # Mihon omits favorite=true when writing protobuf defaults.
    work = Work(0, "", "", True, [], [], {})
    for field, value in _fields(
        buf, {1: (0,), 2: (2,), 3: (2,), 16: (2,), 17: (0, 2), 100: (0,), 104: (2,)}
    ):
        if field == 1:
            work.source = value
        elif field == 2:
            work.url = _text(value)
        elif field == 3:
            work.title = _text(value)
        elif field == 100:
            work.favorite = bool(value)
        elif field == 16:
            chapter = _message(value, {1: (2,), 2: (2,), 4: (0,), 6: (0,)})
            work.chapters.append(
                Chapter(
                    _text(chapter.get(1, b"")),
                    _text(chapter.get(2, b"")),
                    bool(chapter.get(4)),
                    chapter.get(6, 0),
                )
            )
        elif field == 17:
            if isinstance(value, int):
                work.categories.append(value)
            else:
                offset = 0
                while offset < len(value):
                    category, offset = _number(value, offset)
                    work.categories.append(category)
                    if len(work.categories) > 10000:
                        raise ValueError("单部作品的备份记录过多")
        else:
            history = _message(value, {1: (2,), 2: (0,)})
            url = _text(history.get(1, b""))
            stamp = history.get(2, 0)
            if url and 0 < stamp < 253402300800000:
                work.history[url] = max(work.history.get(url, 0), stamp)
        if (
            len(work.chapters) > 100000
            or len(work.history) > 100000
            or len(work.categories) > 10000
        ):
            raise ValueError("单部作品的备份记录过多")
    return work


def read(stream):
    compressed = stream.read(MAX_UPLOAD + 1)
    if len(compressed) > MAX_UPLOAD:
        raise ValueError("备份超过 32 MiB")
    if not compressed.startswith(b"\x1f\x8b"):
        raise ValueError("未识别此备份格式。请选择 gzip 封装的 Mihon 书库备份。")
    try:
        with gzip.GzipFile(fileobj=BytesIO(compressed)) as archive:
            raw = archive.read(MAX_CONTENT + 1)
    except (OSError, EOFError, StructError, ZlibError) as exc:
        raise ValueError("无法读取压缩备份，请检查文件是否完整") from exc
    if len(raw) > MAX_CONTENT:
        raise ValueError("备份解压后超过 96 MiB")
    sources, groups, works = {}, {}, []
    chapters = 0
    for field, value in _fields(memoryview(raw), {1: (2,), 2: (2,), 101: (2,)}):
        if field == 1:
            work = _work(value)
            chapters += len(work.chapters)
            works.append(work)
            if len(works) > 10000 or chapters > 400000:
                raise ValueError("备份作品或章节数量超过单次导入范围")
        else:
            row = _message(value, {1: (2,), 2: (0,)})
            ident, name = row.get(2, 0), _text(row.get(1, b""))
            table = sources if field == 101 else groups
            if ident in table and table[ident] != name:
                if field == 101:
                    raise ValueError("备份中的同一来源编号对应不同名称，请在原阅读器核对后重新导出")
                raise ValueError("备份中的分组序号重复，请在原阅读器重新排列分组后导出")
            table[ident] = name
    if not works:
        raise ValueError("文件中没有可识别的漫画书目。请确认备份包含书库并使用受支持的格式。")
    if not any(work.url or work.title for work in works):
        raise ValueError("未识别到作品标题或地址，无法从这份备份预览书库。")
    return sha256(compressed).hexdigest(), works, sources, groups
