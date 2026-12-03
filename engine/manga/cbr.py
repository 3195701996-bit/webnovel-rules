"""Convert one personal RAR comic into a deterministic CBZ for the offline importer."""
from contextlib import contextmanager
import ctypes as ct
from ctypes.util import find_library
from functools import lru_cache
from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
import stat
from struct import unpack
import sys
from tempfile import TemporaryFile
from zipfile import ZipFile, ZipInfo
from zlib import crc32

from .image_validation import MAX_PAGE
from .local_cbz import MAX_ARCHIVE, PAGE_TYPES

RAR4 = b'Rar!\x1a\x07\x00'
RAR5 = b'Rar!\x1a\x07\x01\x00'
CHUNK = 128 * 1024
MAX_MEMBERS = 20_000


@lru_cache(maxsize=1)
def _decoder():
    mobile = hasattr(sys, "getandroidapilevel")
    library = "libreader_cbr_archive.so" if mobile else find_library("archive")
    ptr = ct.c_void_p
    try:
        if not library:
            raise OSError
        lib = ct.CDLL(library)
        for name, result, params in (
            ("archive_read_new", ptr, []),
            ("archive_read_support_format_rar", ct.c_int, [ptr]),
            ("archive_read_support_format_rar5", ct.c_int, [ptr]),
            ("archive_read_open_fd", ct.c_int, [ptr, ct.c_int, ct.c_size_t]),
            ("archive_read_next_header", ct.c_int, [ptr, ct.POINTER(ptr)]),
            ("archive_entry_pathname_utf8", ct.c_char_p, [ptr]),
            ("archive_entry_filetype", ct.c_uint, [ptr]),
            ("archive_entry_size_is_set", ct.c_int, [ptr]),
            ("archive_entry_size", ct.c_int64, [ptr]),
            ("archive_entry_is_encrypted", ct.c_int, [ptr]),
            ("archive_entry_symlink", ptr, [ptr]),
            ("archive_entry_hardlink", ptr, [ptr]),
            ("archive_read_data", ct.c_ssize_t, [ptr, ptr, ct.c_size_t]),
            ("archive_read_free", ct.c_int, [ptr]),
        ):
            symbol = getattr(lib, name)
            symbol.argtypes = params
            symbol.restype = result
        return lib
    except (OSError, AttributeError):
        message = "安装包缺少 CBR 解码库" if mobile else "请为书库服务安装支持 RAR 和 RAR5 的 libarchive"
        raise ValueError(message) from None


def _check(status):
    if status != 0:
        raise ValueError("CBR 数据损坏、加密或使用了不支持的压缩方式")


def _read_exact(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise ValueError("CBR 文件头或结束标记不完整")
    return data


def _vint(stream, max_bytes=10):
    value = 0
    for offset in range(max_bytes):
        byte = _read_exact(stream, 1)[0]
        value |= (byte & 127) << (offset * 7)
        if not byte & 128:
            return value
    raise ValueError("CBR 包头长度无效")


def _rar5_block(stream, first):
    checksum = int.from_bytes(_read_exact(stream, 4), "little")
    size_start = stream.tell()
    size = _vint(stream, 3)
    prefix_length = stream.tell() - size_start
    stream.seek(size_start)
    # The three-byte size field bounds each header below 2 MiB.
    header = _read_exact(stream, prefix_length + size)
    if crc32(header) != checksum:
        raise ValueError("CBR 包头校验失败")
    fields = BytesIO(header)
    fields.seek(prefix_length)
    kind, flags = _vint(fields), _vint(fields)
    if flags & 1:
        _vint(fields)  # extra area size
    packed = _vint(fields) if flags & 2 else 0
    if first:
        if kind == 4:
            raise ValueError("不支持加密 CBR")
        if kind != 1:
            raise ValueError("CBR 主文件头无效")
        if _vint(fields) & 1:
            raise ValueError("请选择单卷 CBR，无法单独导入分卷")
    if kind == 5 and _vint(fields) & 1:
        raise ValueError("CBR 缺少后续分卷")
    return packed, kind == 5


def _rar4_block(stream, first):
    base = _read_exact(stream, 7)
    checksum, kind, flags, size = unpack("<HBHH", base)
    if size < 7:
        raise ValueError("CBR 包头长度无效")
    fields = _read_exact(stream, size - 7)
    if first:
        if kind != 0x73:
            raise ValueError("CBR 主文件头无效")
        if flags & 0x81:
            raise ValueError("不支持分卷或加密 CBR")
    if kind == 0x74 and flags & 0x07:
        raise ValueError("不支持分卷或加密 CBR 文件条目")
    packed = 0
    if flags & 0x8000 or kind in (0x74, 0x7a):
        packed = int.from_bytes(_read_exact(BytesIO(fields), 4), "little")
        if kind in (0x74, 0x7a) and flags & 0x100 and any(fields[25:29]):
            raise ValueError("CBR 文件过大")
    if kind == 0x7b:
        if flags & 1 or crc32(base[2:] + fields) & 0xffff != checksum:
            raise ValueError("CBR 缺少有效的单卷结束标记")
    return packed, kind == 0x7b


def _validate_framing(stream, length):
    # libarchive can report EOF at a clean file boundary even when the next
    # member and the actual end header are missing. Walk block lengths before
    # decoding so a partial book is never published as a complete import.
    stream.seek(0)
    signature = _read_exact(stream, 7)
    solid = False
    if signature == RAR4:
        stream.seek(10)  # Main header flags, after signature, CRC and block type.
        solid = bool(int.from_bytes(_read_exact(stream, 2), "little") & 0x08)
        stream.seek(len(RAR4))
        block = _rar4_block
    elif signature + stream.read(1) == RAR5:
        block = _rar5_block
    else:
        raise ValueError("所选 CBR 缺少有效的 RAR 文件头")
    for index in range(2 * MAX_MEMBERS + 3):  # includes RAR service blocks
        packed, end = block(stream, index == 0)
        if packed > length - stream.tell():
            raise ValueError("CBR 文件内容不完整")
        if end:
            stream.seek(0)
            return solid
        stream.seek(packed, 1)
    raise ValueError("CBR 内条目过多")


def _member_name(raw):
    if not raw:
        raise ValueError("CBR 内文件名无法读取")
    try:
        name = raw.decode("utf-8").replace("\\", "/").removesuffix("/")
    except UnicodeError:
        raise ValueError("CBR 内文件名不能解码为 UTF-8") from None
    if (not name or len(name.encode()) > 4096 or not name.isprintable() or PureWindowsPath(name).drive
            or any(part in ("", ".", "..") for part in name.split("/"))):
        raise ValueError("CBR 内的路径无效")
    return name


def _member_limit(name):
    path = PurePosixPath(name)
    if path.name.casefold() == "comicinfo.xml":
        return 2 << 20
    return MAX_PAGE if path.suffix.lower() in PAGE_TYPES else MAX_ARCHIVE


def _convert(source, out):
    lib = _decoder()
    reader = lib.archive_read_new()
    if not reader:
        raise ValueError("无法初始化 CBR 解码器")
    try:
        _check(lib.archive_read_support_format_rar(reader))
        _check(lib.archive_read_support_format_rar5(reader))
        _check(lib.archive_read_open_fd(reader, source.fileno(), CHUNK))
        entry, buf = ct.c_void_p(), ct.create_string_buffer(CHUNK)
        view = memoryview(buf).cast("B")
        total = 0
        seen = set()
        with ZipFile(out, "w") as dest:
            while True:
                status = lib.archive_read_next_header(reader, ct.byref(entry))
                if status == 1:  # ARCHIVE_EOF
                    break
                _check(status)
                name = _member_name(lib.archive_entry_pathname_utf8(entry))
                if name in seen or len(seen) >= MAX_MEMBERS:
                    raise ValueError("CBR 内路径重复或条目过多")
                seen.add(name)
                if (lib.archive_entry_is_encrypted(entry) or lib.archive_entry_hardlink(entry)
                        or lib.archive_entry_symlink(entry)):
                    raise ValueError("CBR 含加密条目或文件链接")
                kind = lib.archive_entry_filetype(entry)
                if kind == stat.S_IFDIR:
                    continue
                if kind != stat.S_IFREG or not lib.archive_entry_size_is_set(entry):
                    raise ValueError("CBR 包含无法校验的文件条目")
                size = lib.archive_entry_size(entry)
                limit = _member_limit(name)
                if not 0 <= size <= limit or total + size > MAX_ARCHIVE:
                    raise ValueError("CBR 展开体积超过上限")
                total += size
                # ZipInfo supplies a fixed timestamp; reselecting a CBR retains its shelf identity.
                with dest.open(ZipInfo(name), "w") as target:
                    written = 0
                    while True:
                        n = lib.archive_read_data(reader, buf, len(buf))
                        if n == 0:
                            break
                        if n < 0 or written + n > size:
                            raise ValueError("CBR 文件解压或长度校验失败")
                        target.write(view[:n])
                        written += n
                    if written != size:
                        raise ValueError("CBR 文件内容不完整")
    finally:
        lib.archive_read_free(reader)


@contextmanager
def reading_copy(stream):
    with TemporaryFile(buffering=0) as source, TemporaryFile() as converted:
        while chunk := stream.read(CHUNK):
            if source.tell() + len(chunk) > MAX_ARCHIVE:
                raise ValueError("CBR 文件过大")
            source.write(chunk)
        if _validate_framing(source, source.tell()):
            from .rar4_solid import convert
            convert(source, converted)
        else:
            _convert(source, converted)
        if converted.tell() > MAX_ARCHIVE:
            raise ValueError("CBR 阅读副本超过导入上限")
        converted.seek(0)
        yield converted
