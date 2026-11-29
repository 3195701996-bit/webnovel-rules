"""Compare the actual cache transformation and bind a cleaning decision to the reviewed edition."""
from collections import Counter
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import threading

from .app_utils import cache_key_of, read_progress_map, update_json, InvalidProgressStore
from .cleaner import clean_text, is_chapter_heading
from .novel_review import review_chapter
from .text_recovery import save_cleaned_cache

_LOCKS = tuple(threading.Lock() for _ in range(32))


class ReviewError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _keep_path(directory):
    return Path(directory).parent.parent / "novel_cleaning_exceptions.json"


def kept_ids(directory):
    try:
        value = read_progress_map(_keep_path(directory)).get(Path(directory).name, [])
    except InvalidProgressStore as exc:
        raise ReviewError("章节保留设置无法读取，请检查配置备份", 409) from exc
    if not isinstance(value, list) or not all(isinstance(i, str) and re.fullmatch(r'[0-9a-f]{64}', i) for i in value):
        raise ReviewError("章节保留设置格式异常", 409)
    return set(value)


def chapter_id(chapter):
    return _sha(chapter['url'])


def _read(directory, chapter):
    path = Path(directory, cache_key_of(chapter['url']) + '.cache')
    if path.is_symlink():
        raise ReviewError("章节缓存路径异常", 409)
    with path.open(encoding="utf-8", newline="") as stream:
        return stream.read()


def _transform(raw, trace=None):
    first, sep, rest = raw.partition('\n')
    head, body = (first + sep, rest) if is_chapter_heading(first) else ('', raw)
    cleaned = clean_text(body, trace=trace)
    empty_after = bool(body.strip()) and not cleaned.strip()
    after = raw if empty_after or cleaned.strip() == body.strip() else head + cleaned
    return body, after, empty_after


def _edition(raw, after):
    return _sha(_sha(raw) + _sha(after))


def _scan(directory, chapters, kept):
    rows, failed, promotions = [], [], []
    total_review = scanned = auto_retained = 0
    revision = hashlib.sha256(json.dumps([Path(directory).name, sorted(kept)]).encode())
    paths = Counter(cache_key_of(ch['url']) for ch in chapters
                    if isinstance(ch, dict) and isinstance(ch.get('url'), str) and ch['url'])
    for index, ch in enumerate(chapters, 1):
        url = ch.get('url') if isinstance(ch, dict) else None
        name = str(ch.get('name') or '') if isinstance(ch, dict) else ''
        revision.update(json.dumps([index, url, name], ensure_ascii=False).encode())
        if not isinstance(url, str) or not url:
            failed.append(dict(index=index, reason="章节缺少来源标识"))
            continue
        try:
            raw = _read(directory, ch)
        except FileNotFoundError:
            continue
        except (ValueError, OSError) as exc:
            failed.append(dict(index=index, reason=str(exc)))
            continue
        scanned += 1
        ident = chapter_id(ch)
        body, after, empty_after = _transform(raw)
        advice = review_chapter(name, raw)
        auto_retained += int(empty_after)
        if advice:
            total_review += 1
            if len(promotions) < 100:
                promotions.append(dict(index=index, name=name, **advice))
        version = _edition(raw, after)
        revision.update(version.encode())
        if raw == after and ident not in kept and not advice and not empty_after:
            continue
        if paths[cache_key_of(url)] > 1:
            failed.append(dict(index=index, reason="多个目录项共用一份章节缓存，请先核对目录"))
            continue
        removed, samples = 0, []
        if raw != after:
            for line in body.splitlines():
                if line.strip() and not clean_text(line).strip():
                    removed += 1
                    if len(samples) < 3:
                        samples.append(line.strip()[:80])
        rows.append(dict(id=ident, index=index, name=name, version=version, kept=ident in kept,
                         changed=raw != after, review_reason=("清洗会移除全部正文，已自动保留整章原文。" if empty_after
                                                           else advice['reason'] if advice else ''), removed_lines=removed,
                         removed_chars=max(0, len(raw) - len(after)), samples=samples))
    report = dict(scanned=scanned, chapters=len(chapters), already_clean=scanned - sum(r["changed"] for r in rows),
                  review_count=total_review, auto_retained_count=auto_retained, review_items=promotions, review_truncated=total_review > len(promotions),
                  failed=failed, revision=revision.hexdigest())
    return rows, report


def chapter_diff(directory, chapters, ident, version, page):
    match = [c for c in chapters if isinstance(c, dict) and isinstance(c.get("url"), str) and c["url"] and chapter_id(c) == ident]
    if len(match) != 1:
        raise ReviewError("目录已变化，请重新预览", 409)
    try:
        raw = _read(directory, match[0])
    except (OSError, UnicodeError) as exc:
        raise ReviewError("章节已变化，请重新预览", 409) from exc
    trace = []
    _, after, _ = _transform(raw, trace)
    if version != _edition(raw, after):
        raise ReviewError("章节已变化，请重新预览", 409)
    left, right = raw.splitlines(keepends=True), after.splitlines(keepends=True)
    seen, selected = 0, None
    for tag, a, b, c, d in SequenceMatcher(None, left, right).get_opcodes():
        if tag == "equal":
            continue
        old, new = ''.join(left[a:b]), ''.join(right[c:d])
        width = 2400
        count = max(1, (max(len(old), len(new)) + width - 1) // width)
        if seen <= page < seen + count:
            offset = (page - seen) * width
            # Return Unicode code-point ranges within the displayed slice. Equal edges
            # stay legible when a short URL was removed from a long dialogue line.
            common = min(len(old), len(new))
            prefix = 0
            while prefix < common and old[prefix] == new[prefix]:
                prefix += 1
            suffix = 0
            while suffix < common - prefix and old[-suffix-1] == new[-suffix-1]:
                suffix += 1

            def changed_range(text):
                end = min(offset + width, len(text))
                start = min(end, max(prefix, offset))
                stop = min(end, max(start, len(text) - suffix))
                return [max(0, start - offset), max(0, stop - offset)]

            selected = dict(line=a + 1, before=old[offset:offset+width], after=new[offset:offset+width],
                            before_range=changed_range(old), after_range=changed_range(new),
                            part=page - seen + 1, parts=count)
        seen += count
    if page < 0 or page >= max(1, seen):
        raise ReviewError("差异页码无效")
    return dict(page=page, total=seen, change=selected, rules=trace)


def reclean(directory, chapters, *, dry, revision=None, keep=None):
    with _LOCKS[hash(str(directory)) % len(_LOCKS)]:
        old = kept_ids(directory)
        rows, report = _scan(directory, chapters, old)
        if revision is not None and revision != report["revision"]:
            raise ReviewError("正文、目录或保留设置已变化，请重新预览", 409)
        owners = {row['id'] for row in rows}
        selected = old
        if keep is not None:
            if (dry or not revision or not isinstance(keep, list)
                    or any(not isinstance(i, str) or i not in owners for i in keep)):
                raise ReviewError("保留章节与此次预览不匹配")
            selected = old.difference(owners).union(keep)
        if revision and not dry and report['failed']:
            raise ReviewError("部分章节无法核对，请重新预览后处理", 409)
        if not dry and selected != old:
            def save(store):
                if selected:
                    store[Path(directory).name] = sorted(selected)
                else:
                    store.pop(Path(directory).name, None)
                return store
            update_json(str(_keep_path(directory)), save, default={}, require_mapping=True)
        changed = removed_lines = removed_chars = 0
        samples = []
        for row in rows:
            if row['id'] in selected or not row['changed']:
                continue
            if not dry:
                try:
                    ch = chapters[row['index'] - 1]
                    raw = _read(directory, ch)
                    _, after, _ = _transform(raw)
                    if _edition(raw, after) != row['version']:
                        raise ReviewError("扫描后正文已变化，已保留新内容")
                    save_cleaned_cache(directory, cache_key_of(ch['url']) + '.cache', raw, after)
                except (OSError, ValueError) as exc:
                    report['failed'].append(dict(index=row['index'], reason=str(exc)))
                    continue
            changed += 1
            removed_lines += row['removed_lines']
            removed_chars += row['removed_chars']
            samples.extend(row['samples'][:3-len(samples)])
        report.update(ok=True, dry_run=dry, changed=changed, removed_lines=removed_lines, removed_chars=removed_chars,
                      samples=samples, kept_count=len(selected & owners))
        if dry:
            report['candidates'] = [{k:v for k,v in row.items() if k != 'samples'} for row in rows]
        return report
