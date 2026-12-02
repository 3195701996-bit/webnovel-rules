"""Import a local novel into the same chapter cache used by both readers."""

import codecs
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from .app_utils import cache_key_of, now_iso
from . import import_tags, local_pdf


_LEGACY_HEADING = re.compile(
    r'^(?:第[零〇一二两三四五六七八九十百千万廿卅\d]+(?:[.．-]\d+)?[章节節回卷部篇話话]'
    r'|chapter\s+\d+(?:\.\d+)?|序章|楔子|序言|前言|后记|後記|尾声|尾聲|番外)'
    r'(?:$|[\s：:、.．·（(\-].{0,100}$)', re.IGNORECASE)
# Only accept a stand-alone Roman ordinal or an explicitly separated title.
# An ordinary sentence such as "Chapter I discussed yesterday" stays in the text.
_ROMAN_HEADING = re.compile(
    r'chapter\s+(?=[mdclxvi])m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})'
    r'(?:ix|iv|v?i{0,3})(?:[.]|\s*[:：—–-]\s*\S.{0,99})?', re.IGNORECASE | re.ASCII)


def _default_heading(text):
    return _LEGACY_HEADING.fullmatch(text) or _ROMAN_HEADING.fullmatch(text)


_CONTROL = re.compile(r'[\x00-\x08\x0b\x0e-\x1f]')


def _txt_encoding(path):
    with path.open('rb') as stream:
        prefix = stream.read(4)
    if prefix.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encodings = ('utf-32',)
    elif prefix.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encodings = ('utf-16',)
    else:
        encodings = ('utf-8-sig', 'gb18030')
    for encoding in encodings:
        try:
            with path.open(encoding=encoding) as stream:
                while block := stream.read(65536):
                    if _CONTROL.search(block):
                        raise ValueError('文件含有非文本内容，请选择小说 TXT')
            return encoding
        except UnicodeDecodeError:
            continue
    raise ValueError('无法识别 TXT 编码，请使用 UTF-8、带字节序标记的 Unicode 或 GB18030')


def _import_txt(original, stage, identity):
    from .novel_volumes import volume_heading

    chapters = []
    volume = volume_id = volume_number = ""
    header = '正文'
    pending = []
    output = None
    try:
        with original.open(encoding=_txt_encoding(original)) as source:
            for line in source:
                stripped = line.strip()
                if len(stripped) <= 120 and _default_heading(stripped):
                    if output is not None:
                        output.close()
                        output = None
                    marker = volume_heading(stripped)
                    if marker and (not marker[2] or marker[0] != volume_number):
                        volume_number, volume, volume_id = marker[0], marker[1], ""
                    pending.append(stripped)
                    continue
                if output is None:
                    if not stripped:
                        continue
                    if pending:
                        header = ' · '.join(pending)
                        pending.clear()
                    url = f'urn:webnovel:local:{identity}:{len(chapters) + 1}'
                    output = (stage / (cache_key_of(url) + '.cache')).open('w', encoding='utf-8')
                    chapter = {'name': header, 'url': url}
                    if volume:
                        volume_id = volume_id or url
                        chapter.update(volume=volume, volume_id=volume_id)
                    chapters.append(chapter)
                output.write(line)
    finally:
        if output is not None:
            output.close()
    if pending and chapters:
        # Preserve trailing heading-only material without adding an empty chapter.
        path = stage / (cache_key_of(chapters[-1]['url']) + '.cache')
        with path.open('a', encoding='utf-8') as output:
            output.write('\n' + '\n'.join(pending))
    if not chapters:
        raise ValueError('文件没有可阅读的正文')
    return chapters


def import_local_novel(books_dir, filename, stream, *, display_title=None, tag_source="local", tag_type=None):
    """Prepare outside the scanned shelf and publish a complete directory by rename."""
    name = Path(filename.replace('\\', '/')).name
    fmt = Path(name).suffix.lower().lstrip('.')
    if fmt not in ('txt', 'epub', 'pdf'):
        raise ValueError('请选择 TXT、EPUB 或 PDF 文件')
    books = Path(books_dir)
    books.mkdir(parents=True, exist_ok=True)
    title = display_title or Path(name).stem.strip() or '本地小说'
    with tempfile.TemporaryDirectory(prefix='.import-', dir=books) as temp:
        stage = Path(temp) / 'book'
        stage.mkdir()
        original = stage / ('original.' + fmt)
        digest = hashlib.sha256()
        with original.open('wb') as dest:
            while chunk := stream.read(256 * 1024):
                if fmt == "pdf" and dest.tell() + len(chunk) > local_pdf.MAX_BYTES:
                    raise ValueError("PDF 文件不能超过 128 MiB")
                digest.update(chunk)
                dest.write(chunk)
        identity = digest.hexdigest()
        key = ('local_pdf_' if fmt == 'pdf' else 'local_') + identity
        final = books / key

        def existing():
            if (books.parent / import_tags.FILE).exists():
                import_tags.intake(books.parent, import_tags.work_id('novel', key), import_tags.read_intake(final))
            return {'key': key, 'created': False}

        if final.is_dir() and (final / '_state.json').is_file():
            return existing()
        book = {'name': title, 'author': ''}
        if fmt == 'pdf':
            page_count = local_pdf.inspect(original)
            chapters = []  # PDF pages are views of the original, not cached text chapters.
        elif fmt == 'epub':
            from .epub_import import read_epub
            chapters, book = read_epub(original, stage, identity)
            book['name'] = book['name'] or title
        else:
            chapters = _import_txt(original, stage, identity)
        book.update(source_uid='local', book_url='urn:webnovel:local:' + identity)
        state = {'book': book, 'added_at_ms': time.time_ns() // 1_000_000,
                 'chapters': chapters, 'completed': [c['url'] for c in chapters], 'failed': {},
                 'updated_at': now_iso(), 'local_import': {'format': fmt, 'sha256': identity, 'filename': name}}
        origin = import_tags.record_intake(stage, tag_source, tag_type or fmt)
        if fmt == 'pdf':
            state['local_import']['page_count'] = page_count
        if fmt == 'txt':
            state['local_import']['heading_version'] = 2
        (stage / '_state.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        try:
            os.rename(stage, final)
        except OSError as error:
            if error.errno in (errno.EEXIST, errno.ENOTEMPTY) and (final / '_state.json').is_file():
                return existing()
            raise
        import_tags.intake(books.parent, import_tags.work_id('novel', key), origin)
        return {'key': key, 'created': True}
