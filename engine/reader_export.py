"""共享 TXT 与 EPUB 的目录、清洗、缺章报告和内容级预览版本。"""

import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from .app_utils import cache_key_of, text_write_lock
from .cleaner import clean_text
from .novel_review import review_chapter
from .cleaning_review import chapter_id
from .epub_export import EpubWriter
from .epub_editions import Edition, EditionConflict
from .novel_annotations import edition_id
from .epub_export_integrity import check_export_integrity
from .epub_assets import asset_path

_CHAPTER_PREFIX = re.compile(r'^第[零〇一二三四五六七八九十百千万两\d]+章[\s:：、.．]*')


class ChapterAssetError(ValueError):
    def __init__(self, index, name, url, filename, reason):
        super().__init__(f'原目录第{index}项「{name}」：{reason}（{filename}）')
        self.issue = {'source_index': index, 'name': name, 'chapter_url': url,
                      'resource': filename, 'message': str(self)}


def _asset_bytes(book_dir, filename, label):
    path = asset_path(book_dir, filename)
    if not path.is_file():
        raise ValueError(f'{label}缺少本地插图')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != filename.split('.')[0]:
        raise ValueError(f'{label}的插图内容已改变')
    return data


def local_book_cover(book_dir, book, imported):
    filename = book.get("epub_cover")
    if filename:
        return filename, _asset_bytes(book_dir, filename, '封面'), ''
    if filename == '':
        return '', b'', book.get("epub_cover_notice") or '原书未标注封面'
    if imported.get("format") == "epub":
        from .epub_import import original_cover
        original = Path(book_dir) / "original.epub"
        if original.is_symlink():
            raise ValueError('导入原文件路径异常')
        if original.is_file():
            return original_cover(original, imported.get("sha256"))
        return '', b'', '导入原文件缺失，无法恢复封面'
    from .novel_cover import cached_cover, source_url
    url = source_url(book)
    if url:
        try:
            return cached_cover(book_dir, url) or ('', b'', '封面尚未缓存')
        except ValueError:
            return '', b'', '本地书源封面无法解码'
    return '', b'', '无封面'


def reader_book_options(book_key, state):
    book = state.get("book") or {}
    return {
        "book_key": book_key,
        "book_title": re.sub(r'[\r\n\x00]', ' ', str(book.get("name") or book_key)),
        "author": str(book.get("author") or ""),
        "language": book.get("language") or "",
        "page_direction": book.get("page_direction") or "",
        "book_metadata": book,
        "local_import": state.get("local_import"),
        "failed_urls": state.get("failed") or {},
        "completed_urls": state.get("completed") or (),
    }


def build_reader_export(book_dir, chapters, *, clean=True, omit_promotions=False, preview=False,
                        output_format="txt", book_key="", book_title="", author="", language="", page_direction="", vertical=False, preserve=frozenset(),
                        book_metadata=None, local_import=None, inspect_epub=False, edition=None,
                        start_index=1, allow_empty_preview=False, keep_missing=False,
                        failed_urls=(), completed_urls=(), describe_accessibility=True):
    """返回文件与目录清单。预览仅计算清单和内容摘要，文件位置返回 None。

    每个导出章节按连续序号命名，原始序号/标题在清单中保留。
    不以相似正文、相同章号去重，不写book.txt、缓存、目录或阅读进度。
    """
    if output_format not in ("txt", "epub"):
        raise ValueError("未知阅读版格式")
    if inspect_epub and (preview or output_format != "epub"):
        raise ValueError("成品检查需要生成 EPUB")
    digest = hashlib.sha256(json.dumps({'format': 1, 'clean': clean, 'omit_promotions': omit_promotions}, sort_keys=True).encode())
    if keep_missing:
        completed_urls = frozenset(completed_urls)
        digest.update(b"keep-missing-v1")
    if output_format == "epub":
        source_edition = edition_id(book_key, {'book': book_metadata, 'local_import': local_import})
        if edition is not None and edition.previous.get('source_edition') != source_edition:
            raise EditionConflict('这份 EPUB 来自本书的另一来源版本。')
        digest.update(json.dumps(["epub-3", source_edition, book_key, book_title, author, language, page_direction], ensure_ascii=False).encode())
    if preserve:
        digest.update(b"chapter-exceptions\0" + json.dumps(sorted(preserve)).encode())
    output = None if preview else tempfile.TemporaryFile(mode='w+b')
    exported, omitted, missing = [], [], []
    protected_count = 0
    retained = []
    included_images = set()
    image_count = 0
    unavailable_count = 0
    image_report = {}
    cover_file = ''
    with ExitStack() as resources:
        if output is not None:
            resources.callback(output.close)
        archive = epub = None
        if output is not None and output_format == "epub":
            archive = resources.enter_context(ZipFile(output, "w", compression=ZIP_DEFLATED))
            epub = EpubWriter(archive, language, page_direction, vertical=vertical,
                              describe_accessibility=describe_accessibility)
            if edition is None:
                edition = Edition(book_key)
        if output_format == "epub":
            cover_file, cover_bytes, notice = local_book_cover(book_dir, book_metadata or {}, local_import or {})
            digest.update(json.dumps(['cover', cover_file, notice], ensure_ascii=False).encode())
            image_report.update(has_cover=bool(cover_file), cover_notice=notice,
                                can_fetch_cover=notice in ('封面尚未缓存', '本地书源封面无法解码') and not local_import)
            if cover_file:
                included_images.add(cover_file)
                if epub is not None:
                    epub.image(cover_file, cover_bytes)
            del cover_bytes
        for index, chapter in enumerate(chapters or [], start_index):
            if not isinstance(chapter, dict) or not isinstance(chapter.get('url'), str) or not chapter['url']:
                raise ValueError('目录存在无效章节，无法生成阅读版')
            name = str(chapter.get('name') or '').strip()
            url = str(chapter['url'])
            path = os.path.join(book_dir, cache_key_of(url) + '.cache')
            if os.path.dirname(os.path.realpath(path)) != os.path.realpath(book_dir):
                raise ValueError('章节缓存路径异常')
            try:
                with text_write_lock(path), open(path, encoding='utf-8', newline='') as f:
                    raw = f.read()
            except FileNotFoundError:
                raw = None
            # 包括缺失位置和完整内容哈希，不只用mtime/size判断预览是否变化。
            digest.update(json.dumps([index, url, name, None if raw is None else hashlib.sha256(raw.encode()).hexdigest()], ensure_ascii=False).encode())
            placeholder = raw is None or not raw.strip()
            if placeholder:
                row = {'source_index': index, 'name': name}
                missing.append(row)
                if not keep_missing:
                    continue
                if url in failed_urls:
                    reason, message = 'failed', '本章下载失败。'
                elif raw is not None or url in completed_urls:
                    reason, message = 'missing_cache', '本章的本地正文缺失。'
                else:
                    reason, message = 'not_downloaded', '本章尚无已下载的正文。'
                row['reason'] = reason
                body = f'{message}补下载后重新导出即可阅读。'
                if name:
                    body += '\n原目录标题：' + re.sub(r'\s+', ' ', name)
            else:
                protected = chapter_id(chapter) in preserve
                protected_count += int(protected)
                review = review_chapter(name, raw)
                if omit_promotions and review and not protected:
                    digest.update(json.dumps(['omitted', review], ensure_ascii=False, sort_keys=True).encode())
                    omitted.append({'source_index': index, 'name': name, 'reason': review['reason']})
                    continue
                body = raw.strip()
                # 只移除完整相等的缓存首部标题，不用前缀或局部指纹猜测正文。
                if name:
                    while body == name or body.startswith(name + '\n') or body.startswith(name + '\r\n'):
                        body = body[len(name):].lstrip('\r\n')
                if clean and not protected:
                    cleaned = clean_text(body)
                    if body.strip() and not cleaned.strip():
                        retained.append({'source_index': index, 'name': name})
                    else:
                        body = cleaned
                if not body.strip() and not (chapter.get("title_only") and raw.strip() == name):
                    raise ValueError(f'目录第{index}项处理后没有正文，请检查缓存或导出选项')
            title = re.sub(r'\s+', ' ', name).strip()
            title = _CHAPTER_PREFIX.sub('', title).strip()
            number = len(exported) + 1
            heading = f'第{number}章' + (' ' + title if title else '')
            if placeholder:
                heading += ' 〔缺章〕'
            images = {} if placeholder else (chapter.get("images") or {})
            if output_format == "txt" and images:
                lines = []
                for line in body.splitlines():
                    picture = images.get(line.strip())
                    if picture is None:
                        lines.append(line)
                    elif not picture.get("decorative"):
                        alt = picture.get("alt") or ""
                        lines.append(f'〔插图：{alt}〕' if alt else '〔插图〕')
                body = '\n'.join(lines)
            text = body.replace('\r\n', '\n').replace('\r', '\n').strip().replace('\n', '\r\n')
            encoded = (heading + '\r\n\r\n' + text + '\r\n\r\n').encode('utf-8')
            digest.update(encoded)
            if output_format == "epub" and not placeholder and chapter.get("unavailable_images"):
                expected = Counter(chapter["unavailable_images"])
                present = Counter(line.strip() for line in body.splitlines())
                unavailable_count += sum((expected & present).values())
            if output_format == "epub" and images:
                lines = [line.strip() for line in body.splitlines()]
                image_count += sum(line in images for line in lines)
                lines = set(lines)
                images = {key: value for key, value in images.items() if key in lines}
                digest.update(json.dumps(images, ensure_ascii=False, sort_keys=True).encode())
                for picture in images.values():
                    filename = picture["file"]
                    if filename in included_images:
                        continue
                    try:
                        data = _asset_bytes(book_dir, filename, f'第{index}项')
                    except ValueError as exc:
                        raise ChapterAssetError(index, name, url, filename, exc) from exc
                    if epub is not None:
                        epub.image(filename, data)
                    included_images.add(filename)
            cid = edition.chapter(url, name, body, images, placeholder=placeholder) if edition is not None else None
            if epub is not None:
                epub.chapter(heading, body, images, cid=cid)
            elif output is not None:
                output.write(encoded)
            exported.append({'source_index': index, 'export_index': number, 'name': name, 'heading': heading})
        placeholders = len(missing) if keep_missing else 0
        available = len(exported) - placeholders
        if not available and not (preview and allow_empty_preview):
            raise ValueError('没有可导出的本地正文章节')
        if edition is not None:
            edition.compare([book_title, author, language, page_direction, vertical, cover_file, clean, omit_promotions])
        if epub is not None:
            history = edition.append_history(epub)
            epub.finish(book_key, book_title, author, cover_file)
            edition.write_manifest(archive, history, source_edition)
            archive.close()
            pages = [*exported, {'source_index': 0, 'name':'修订记录'}] if history else exported
            accessibility = {'warnings': [], 'review': [], 'documents_checked': 0, 'documents_expected': 0} if inspect_epub else None
            issues = check_export_integrity(output, pages, collect=inspect_epub,
                                            chapter_ids=[cid for cid, _ in epub.chapters], accessibility=accessibility)
        if output is not None:
            output.seek(0)
        if output_format == "epub":
            image_report.update(vertical=vertical, illustration_count=image_count, image_file_count=len(included_images),
                                unavailable_image_count=unavailable_count)
            digest.update(json.dumps(image_report, sort_keys=True).encode())
        if inspect_epub:
            image_report['issues'] = issues
            image_report['accessibility'] = accessibility
            output = None  # ExitStack closes the inspected artifact, even on success.
        else:
            resources.pop_all()
        return output, {**image_report, 'revision': digest.hexdigest(), 'exported_count': len(exported),
                        'omitted_count': len(omitted), 'missing_count': len(missing),
                        'keep_missing': keep_missing, 'placeholder_count': placeholders, 'available_count': available,
                        'auto_retained': retained, 'chapters': exported, 'omitted': omitted, 'missing': missing, 'kept_count': protected_count,
                        'clean': clean, 'omit_promotions': omit_promotions}
