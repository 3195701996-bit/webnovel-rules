"""Read user-supplied StarDict 2.4.2 / 3.0.0 components into a plain-text index."""

from contextlib import ExitStack, contextmanager
import gzip
from hashlib import sha256
from html.parser import HTMLParser
import re
import struct
from tempfile import TemporaryFile
import unicodedata
import zlib


class DictionaryError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


MiB = 1 << 20
UPLOAD_LIMIT = 256 * MiB
LIMITS = {"ifo": 65536, "idx": 64 * MiB, "dict": 512 * MiB, "syn": 64 * MiB}
SUFFIX = re.compile(r"([^/\\\x00]+)\.(ifo|idx(?:\.gz)?|dict(?:\.dz)?|syn)$", re.I)


def normalize(word):
    return unicodedata.normalize("NFKC", word.strip()).lower()


@contextmanager
def components(files):
    """Anonymous temporary streams disappear on failure or process exit."""
    base = None
    streams, sizes, hashes = {}, {}, {}
    with ExitStack() as stack:
        for filename, stream in files:
            match = SUFFIX.fullmatch(filename or "")
            if not match:
                raise DictionaryError("请选择同一部 StarDict 的词典文件")
            name, suffix = match.groups()
            role = suffix.lower().split(".")[0]
            if base not in (None, name) or role in streams:
                raise DictionaryError("文件须同基名，每种组件只能选择一个")
            base = name
            output = streams[role] = stack.enter_context(TemporaryFile())
            digest = sha256()
            if "." in suffix:
                stream = stack.enter_context(gzip.GzipFile(fileobj=stream))
            try:
                while chunk := stream.read(256 * 1024):
                    if output.tell() + len(chunk) > LIMITS[role]:
                        raise DictionaryError("展开后的词典组件超过容量限制", 413)
                    output.write(chunk)
                    digest.update(chunk)
            except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
                raise DictionaryError("压缩词典不完整或校验失败") from exc
            sizes[role] = output.tell()
            hashes[role] = digest.digest()
            output.seek(0)
        if not {"ifo", "idx", "dict"} <= streams.keys():
            raise DictionaryError("请同时选择 .ifo、.idx 或 .idx.gz、.dict 或 .dict.dz")
        identity = sha256(b"".join(role.encode() + hashes[role] for role in sorted(hashes))).hexdigest()
        yield identity, streams, sizes


def metadata(raw, sizes):
    lines = raw.decode("utf-8-sig").splitlines()
    if len(lines) < 2 or lines[0] != "StarDict's dict ifo file":
        raise DictionaryError("词典 .ifo 文件头无效")
    options = {}
    for line in filter(str.strip, lines[1:]):
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or key in options:
            raise DictionaryError("词典 .ifo 配置重复或缺失")
        options[key] = value.strip()
    version = options.get("version")
    bits = options.get("idxoffsetbits", "32")
    if (
        version not in ("2.4.2", "3.0.0")
        or bits not in ("32", "64")
        or bits == "64"
        and version != "3.0.0"
    ):
        raise DictionaryError("不支持的 StarDict 版本或索引位数")
    name = options.get("bookname", "")
    if not name or len(name) > 512:
        raise DictionaryError("词典名称无效")

    def number(key, default=""):
        value = options.get(key, default)
        if not re.fullmatch(r"[0-9]{1,10}", value):
            raise DictionaryError("词典缺少有效的 " + key)
        return int(value)

    count = number("wordcount")
    synonyms = number("synwordcount", "" if "syn" in sizes else "0")
    if not count or bool(synonyms) and "syn" not in sizes or number("idxfilesize") != sizes["idx"]:
        raise DictionaryError("词条数、同义词文件或索引长度与 .ifo 不符")
    sequence = options.get("sametypesequence", "")
    if not re.fullmatch(r"[A-Za-z]{0,64}", sequence):
        raise DictionaryError("词条字段类型无效")
    return (
        dict(name=name, word_count=count, synonym_count=synonyms),
        sequence,
        struct.Struct(">QI" if bits == "64" else ">II"),
    )


def index_records(raw, layout, count):
    pos = 0
    for _ in range(count):
        end = raw.find(b"\0", pos, pos + 256)
        if end <= pos or end + 1 + layout.size > len(raw):
            raise DictionaryError("词头或索引记录不完整")
        word = raw[pos:end].decode("utf-8")
        if not word.strip() or any(ord(c) < 32 for c in word):
            raise DictionaryError("词头含无效字符")
        yield word, layout.unpack_from(raw, end + 1)
        pos = end + 1 + layout.size
    if pos != len(raw):
        raise DictionaryError("词典索引记录数与声明不符")


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skipped = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "iframe", "object"):
            self.skipped += 1
        if not self.skipped and tag in ("br", "p", "div", "li", "tr", "def", "blockquote"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "iframe", "object") and self.skipped:
            self.skipped -= 1
        elif not self.skipped and tag in ("p", "div", "li", "tr", "def", "blockquote"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipped:
            self.parts.append(data)


def definition(raw, sequence):
    fields = []
    pos = 0
    field = 0
    while field < len(sequence) if sequence else pos < len(raw):
        if sequence:
            typ = sequence[field]
        else:
            typ = chr(raw[pos])
            pos += 1
            if not (typ.isascii() and typ.isalpha()):
                raise DictionaryError("词条含无效的字段标识")
        field += 1
        if sequence and field == len(sequence):
            end = after = len(raw)
        elif typ.isupper():
            if pos + 4 > len(raw):
                raise DictionaryError("二进制字段长度缺失")
            size = int.from_bytes(raw[pos : pos + 4], "big")
            pos += 4
            end = after = pos + size
        else:
            end = raw.find(b"\0", pos)
            after = end + 1
        if not pos <= end <= len(raw):
            raise DictionaryError("词条字段超出范围")
        if typ in "mtwynghxk":
            text = raw[pos:end].decode("utf-8")
            if "\0" in text:
                raise DictionaryError("释义含意外的空字符")
            if typ in "ghxk":
                plain = PlainText()
                try:
                    plain.feed(text)
                    plain.close()
                except (AssertionError, ValueError) as exc:
                    raise DictionaryError("词条标记格式无效") from exc
                text = "".join(plain.parts)
            if text.strip():
                fields.append(text.strip())
        pos = after
    return "\n".join(fields) or "此词条没有可显示的文字释义。"


def populate(db, ident, streams, sizes, info, sequence, layout):
    data = streams["dict"]
    expanded = 0
    for ordinal, (word, (offset, size)) in enumerate(
        index_records(streams["idx"].read(), layout, info["word_count"])
    ):
        if offset + size > sizes["dict"]:
            raise DictionaryError("索引指向词典数据之外")
        expanded += size
        if size > MiB or expanded > LIMITS["dict"]:
            raise DictionaryError("单条释义或释义总量超过限制", 413)
        data.seek(offset)
        text = definition(data.read(size), sequence)
        db.execute("INSERT INTO entries VALUES(?,?,?,?)", (ident, ordinal, word, text))
        db.execute("INSERT INTO terms VALUES(?,?,?)", (normalize(word), ident, ordinal))
    if "syn" in streams:
        for alias, (ordinal,) in index_records(
            streams["syn"].read(), struct.Struct(">I"), info["synonym_count"]
        ):
            if ordinal >= info["word_count"]:
                raise DictionaryError("别名指向不存在的词条")
            db.execute("INSERT OR IGNORE INTO terms VALUES(?,?,?)", (normalize(alias), ident, ordinal))
