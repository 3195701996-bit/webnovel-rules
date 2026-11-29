"""共享 TXT 与 EPUB 的目录、清洗、缺章报告和内容级预览版本。"""

import hashlib
import json
import os
import re
import tempfile
from contextlib import ExitStack
from zipfile import ZIP_DEFLATED, ZipFile

from .app_utils import cache_key_of, text_write_lock
from .cleaner import clean_text
from .novel_review import review_chapter
from .cleaning_review import chapter_id
from .epub_export import EpubWriter
from .epub_assets import asset_path

_CHAPTER_PREFIX = re.compile(r'^第[零〇一二三四五六七八九十百千万两\d]+章[\s:：、.．]*')


def build_reader_export(book_dir, chapters, *, clean=True, omit_promotions=False, preview=False,
                        output_format="txt", book_key="", book_title="", author="", language="", page_direction="", preserve=frozenset()):
    """返回文件与目录清单。预览仅计算清单和内容摘要，文件位置返回 None。

    每个导出章节按连续序号命名，原始序号/标题在清单中保留。
    不以相似正文、相同章号去重，不写book.txt、缓存、目录或阅读进度。
    """
    if output_format not in ("txt", "epub"):
        raise ValueError("未知阅读版格式")
    digest = hashlib.sha256(json.dumps({'format': 1, 'clean': clean, 'omit_promotions': omit_promotions}, sort_keys=True).encode())
    if output_format == "epub":
        digest.update(json.dumps(["epub-2", book_key, book_title, author, language, page_direction], ensure_ascii=False).encode())
    if preserve:
        digest.update(b"chapter-exceptions\0" + json.dumps(sorted(preserve)).encode())
    output = None if preview else tempfile.TemporaryFile(mode='w+b')
    exported, omitted, missing = [], [], []
    protected_count = 0
    retained = []
    included_images = set()
    with ExitStack() as resources:
        if output is not None:
            resources.callback(output.close)
        archive = epub = None
        if output is not None and output_format == "epub":
            archive = resources.enter_context(ZipFile(output, "w", compression=ZIP_DEFLATED))
            epub = EpubWriter(archive, language, page_direction)
        for index, chapter in enumerate(chapters or [], 1):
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
            if raw is None or not raw.strip():
                missing.append({'source_index': index, 'name': name})
                continue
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
            images = chapter.get("images") or {}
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
            if output_format == "epub" and images:
                lines = {line.strip() for line in body.splitlines()}
                images = {key: value for key, value in images.items() if key in lines}
                digest.update(json.dumps(images, ensure_ascii=False, sort_keys=True).encode())
                for picture in images.values():
                    filename = picture["file"]
                    if filename in included_images:
                        continue
                    path = asset_path(book_dir, filename)
                    if not path.is_file():
                        raise ValueError(f'第{index}项缺少本地插图')
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != filename.split('.')[0]:
                        raise ValueError(f'第{index}项的插图内容已改变')
                    if epub is not None:
                        epub.image(filename, data)
                    included_images.add(filename)
            if epub is not None:
                epub.chapter(heading, body, images)
            elif output is not None:
                output.write(encoded)
            exported.append({'source_index': index, 'export_index': number, 'name': name, 'heading': heading})
        if not exported:
            raise ValueError('没有可导出的本地正文章节')
        if epub is not None:
            epub.finish(book_key, book_title, author)
            archive.close()
        if output is not None:
            output.seek(0)
        resources.pop_all()
        return output, {'revision': digest.hexdigest(), 'exported_count': len(exported),
                        'omitted_count': len(omitted), 'missing_count': len(missing),
                        'auto_retained': retained, 'chapters': exported, 'omitted': omitted, 'missing': missing, 'kept_count': protected_count,
                        'clean': clean, 'omit_promotions': omit_promotions}
