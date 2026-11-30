"""Versioned single-edition archive with checked, streamed media payloads."""

import hashlib
import json
import re
import stat
import unicodedata
from zipfile import BadZipFile, ZipFile, ZIP_STORED

from engine.epub_assets import ASSET_NAME

FORMAT = "webnovel-book/1"
MAX_BYTES = 8 << 30
MAX_ENTRIES = 100_000
MAX_MANIFEST = 32 << 20
CHUNK = 512 << 10
HASH = re.compile("[0-9a-f]{64}")
PAGE = re.compile(r"[0-9]{1,9}\.(?:jpeg|jpg|png|webp|gif|avif)", re.I)


class TransferError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def segment(value):
    if (
        not isinstance(value, str)
        or not value
        or any(0xD800 <= ord(c) <= 0xDFFF for c in value)
        or len(value.encode("utf-8")) > 255
        or value.startswith(".")
        or ".." in value
        or any(c in "/\\" or ord(c) < 32 for c in value)
    ):
        raise TransferError("作品或文件标识无效")
    return value


def allowed(kind, name):
    if not isinstance(name, str):
        return False
    parts = name.split("/")
    if kind == "novel":
        if len(parts) == 1:
            return name in (
                "_state.json",
                "_metadata.json",
                "_chapters.json",
                "book.txt",
                "original.txt",
                "original.epub",
            ) or bool(re.fullmatch(r"[\w-]{1,60}\.cache|source-cover-[0-9a-f]{64}\.img", name))
        return len(parts) == 2 and (
            (parts[0] == "assets" and ASSET_NAME.fullmatch(parts[1]))
            or (
                parts[0] == ".reclean-originals"
                and re.fullmatch(r"[a-f0-9]{64}\.json", parts[1])
            )
        )
    if kind != "manga":
        return False
    if len(parts) == 1:
        return name in ("_info.json", "original.cbz") or bool(
            re.fullmatch(r"cover\.(?:png|jpg|jpeg|webp|gif|avif)", name, re.I)
        )
    if len(parts) != 2:
        return False
    segment(parts[0])
    return parts[1] == "_processed.json" or bool(PAGE.fullmatch(parts[1]))


def canonical(value):
    try:
        return json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    except (ValueError, RecursionError) as exc:
        raise TransferError("作品记录包含无法转移的数据") from exc


def revision(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def stamp(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode):
        raise TransferError("所选作品含链接或特殊文件，无法转移", 409)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def copy_hash(source, target=None, expected=None):
    total = 0
    digest = hashlib.sha256()
    while block := source.read(CHUNK):
        total += len(block)
        if total > MAX_BYTES or (expected is not None and total > expected):
            raise TransferError("文件长度与预览不符", 409)
        digest.update(block)
        if target is not None:
            target.write(block)
    if expected is not None and total != expected:
        raise TransferError("文件读取不完整", 409)
    return digest.hexdigest()


def create(output, meta, files):
    """Each payload is (path, initial stat) or generated immutable bytes."""
    rows = []
    with ZipFile(output, "w", compression=ZIP_STORED, allowZip64=True) as archive:
        for number, (name, value) in enumerate(sorted(files.items())):
            with archive.open(f"files/{number}", "w", force_zip64=True) as dest:
                if isinstance(value, bytes):
                    size = len(value)
                    digest = hashlib.sha256(value).hexdigest()
                    dest.write(value)
                else:
                    path, initial = value
                    size = initial[2]
                    if stamp(path) != initial:
                        raise TransferError("导出期间文件有变化，请重新预览", 409)
                    with path.open("rb") as inp:
                        digest = copy_hash(inp, dest, size)
                    if stamp(path) != initial:
                        raise TransferError("导出期间文件有变化，请重新预览", 409)
            rows.append(dict(name=name, size=size, sha256=digest))
        manifest = canonical(dict(format=FORMAT, **meta, files=rows))
        if len(manifest) > MAX_MANIFEST:
            raise TransferError("单书清单过大")
        archive.writestr("manifest.json", manifest)


def unpack(upload, directory):
    """The caller supplies a private, freshly created directory outside the library."""
    try:
        with ZipFile(upload) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ENTRIES + 1 or len(entries) != len(
                set(archive.namelist())
            ):
                raise TransferError("转移包条目过多或重复")
            manifest = archive.getinfo("manifest.json")
            if manifest.file_size > MAX_MANIFEST:
                raise TransferError("转移包清单过大")
            meta = json.loads(archive.read(manifest))
            canonical(
                meta
            )  # Reject non-finite numbers and unpaired Unicode surrogates before staging.
            if (
                not isinstance(meta, dict)
                or meta.get("format") != FORMAT
                or meta.get("kind") not in ("novel", "manga")
            ):
                raise TransferError("无法识别单书转移包版本")
            segment(meta.get("key"))
            if meta["kind"] == "manga":
                segment(meta.get("source"))
            rows = meta.get("files")
            if not isinstance(rows, list) or len(rows) != len(entries) - 1 or not rows:
                raise TransferError("转移包文件清单不完整")
            total, names = 0, set()
            for i, row in enumerate(rows):
                if not isinstance(row, dict) or not allowed(
                    meta["kind"], row.get("name")
                ):
                    raise TransferError("转移包含不支持的文件")
                name = row["name"]
                unique = unicodedata.normalize("NFC", name).casefold()
                entry = archive.getinfo(f"files/{i}")
                if (
                    unique in names
                    or entry.flag_bits & 1
                    or type(row.get("size")) is not int
                    or row["size"] != entry.file_size
                    or not isinstance(row.get("sha256"), str)
                    or not HASH.fullmatch(row["sha256"])
                ):
                    raise TransferError("转移包文件清单无效")
                total += entry.file_size
                if total > MAX_BYTES:
                    raise TransferError("单书超出转移容量限制")
                names.add(unique)
            for i, row in enumerate(rows):
                dest = directory / row["name"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(f"files/{i}") as source, dest.open("xb") as out:
                    if copy_hash(source, out, row["size"]) != row["sha256"]:
                        raise TransferError("转移包文件校验失败")
            return meta
    except (
        BadZipFile,
        KeyError,
        UnicodeError,
        RecursionError,
        json.JSONDecodeError,
        NotImplementedError,
        RuntimeError,
    ) as exc:
        raise TransferError("转移包不完整或无法读取") from exc
