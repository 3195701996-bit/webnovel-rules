"""Read a single solid RAR4 in archive order, retaining the decompression dictionary."""
import ctypes as ct
from ctypes.util import find_library
from functools import lru_cache
import mmap
from pathlib import Path
import stat
import sys
from zipfile import ZipFile, ZipInfo
from zlib import crc32

from .local_cbz import MAX_ARCHIVE


@lru_cache(maxsize=1)
def _decoder():
    ptr = ct.c_void_p
    mobile = hasattr(sys, "getandroidapilevel")
    if mobile:
        name = "libreader_unarr.so"
    else:
        filename = "libunarr.dylib" if sys.platform == "darwin" else "libunarr.so"
        local = Path(sys.prefix, "bin", "unarr.dll") if sys.platform == "win32" else Path(sys.prefix, "lib", filename)
        name = str(local) if local.is_file() else find_library("unarr")
    try:
        if not name:
            raise OSError
        lib = ct.CDLL(name)
        for symbol, restype, args in (
            ("ar_open_memory", ptr, [ptr, ct.c_size_t]),
            ("ar_close", None, [ptr]),
            ("ar_open_rar_archive", ptr, [ptr]),
            ("ar_close_archive", None, [ptr]),
            ("ar_parse_entry", ct.c_bool, [ptr]),
            ("ar_at_eof", ct.c_bool, [ptr]),
            ("ar_entry_get_offset", ct.c_int64, [ptr]),
            ("ar_entry_get_size", ct.c_size_t, [ptr]),
            ("ar_entry_uncompress", ct.c_bool, [ptr, ptr, ct.c_size_t]),
        ):
            fn = getattr(lib, symbol)
            fn.argtypes, fn.restype = args, restype
        return lib
    except (OSError, AttributeError):
        message = "安装包缺少固实 CBR 解码库" if mobile else "此 CBR 使用 RAR4 固实压缩，请为书库安装 libunarr，或将原文件另存为 CBZ"
        raise ValueError(message) from None


def _index(source):
    import rarfile
    from .cbr import MAX_MEMBERS, _member_name, _member_limit

    entries = {}
    names = set()
    total = 0
    try:
        with rarfile.RarFile(source, errors="strict") as index:
            if index.needs_password() or len(index.volumelist()) != 1:
                raise ValueError("不支持加密或分卷 CBR")
            for item in index.infolist():
                name = _member_name(item.filename.encode("utf-8"))
                if name in names or len(names) >= MAX_MEMBERS:
                    raise ValueError("CBR 内路径重复或条目过多")
                names.add(name)
                if (item.needs_password() or item.is_symlink() or item.file_redir
                        or item.flags & (rarfile.RAR_FILE_SPLIT_BEFORE | rarfile.RAR_FILE_SPLIT_AFTER)):
                    raise ValueError("CBR 含加密、分卷条目或文件链接")
                kind = stat.S_IFMT(item.mode) if item.host_os == rarfile.RAR_OS_UNIX else 0
                if item.is_dir() and kind in (0, stat.S_IFDIR) and item.file_size == 0:
                    continue
                if not item.is_file() or kind not in (0, stat.S_IFREG):
                    raise ValueError("CBR 包含无法校验的文件条目")
                total += item.file_size
                if not 0 <= item.file_size <= _member_limit(name) or total > MAX_ARCHIVE:
                    raise ValueError("CBR 展开体积超过上限")
                entries[item.header_offset] = (name, item.file_size, item.CRC)
    except (rarfile.Error, UnicodeError) as exc:
        raise ValueError("RAR4 固实 CBR 的文件目录无法校验") from exc
    return entries


def convert(source, out):
    from .cbr import CHUNK

    entries = _index(source)
    lib = _decoder()
    buf = ct.create_string_buffer(CHUNK)
    view = memoryview(buf).cast("B")
    # Map the bounded temporary input without copying the whole comic into the Python heap.
    with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_COPY) as raw:
        stream = lib.ar_open_memory(ct.addressof(ct.c_char.from_buffer(raw)), len(raw))
        if not stream:
            raise ValueError("无法打开 RAR4 固实 CBR")
        try:
            reader = lib.ar_open_rar_archive(stream)
            if not reader:
                raise ValueError("RAR4 固实 CBR 无法识别")
            try:
                with ZipFile(out, "w") as dest:
                    while lib.ar_parse_entry(reader):
                        record = entries.pop(lib.ar_entry_get_offset(reader), None)
                        if record is None or lib.ar_entry_get_size(reader) != record[1]:
                            raise ValueError("RAR4 固实 CBR 的目录与文件不一致")
                        name, remaining, expected = record
                        checksum = 0
                        with dest.open(ZipInfo(name), "w") as target:
                            while remaining:
                                count = min(CHUNK, remaining)
                                if not lib.ar_entry_uncompress(reader, buf, count):
                                    raise ValueError("RAR4 固实 CBR 无法解压或文件校验失败")
                                target.write(view[:count])
                                checksum = crc32(view[:count], checksum)
                                remaining -= count
                        if checksum != expected:
                            raise ValueError("RAR4 固实 CBR 文件校验失败")
                    if entries or not lib.ar_at_eof(reader):
                        raise ValueError("RAR4 固实 CBR 缺少完整文件")
            finally:
                lib.ar_close_archive(reader)
        finally:
            lib.ar_close(stream)
