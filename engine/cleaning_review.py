"""Compare the actual cache transformation and bind a cleaning decision to the reviewed edition."""
from collections import Counter
from contextlib import ExitStack
from difflib import SequenceMatcher
from itertools import groupby
import hashlib
import json
from pathlib import Path
import re
import threading

from .app_utils import cache_key_of, read_progress_map, text_write_lock, update_json, InvalidProgressStore
from . import cleaning_batches
from .cleaner import clean_text, is_chapter_heading
from .cleaning_rules import RuleScope, ReviewError, apply_rules
from .novel_review import review_chapter
from .reading_time import image_markers
from .text_recovery import rule_original, save_cleaned_cache
from .txt_catalog import catalog_change

_LOCKS = tuple(threading.Lock() for _ in range(32))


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


def _transform(raw, chapter, rules, hits, trace=None):
    first, sep, rest = raw.partition('\n')
    title = str(chapter.get("name") or "").strip()
    heading = is_chapter_heading(first) or (title and first.strip() == title)
    head, body = (first + sep, rest) if heading else ('', raw)
    markers = image_markers(chapter)

    def clean_chunk(chunk):
        if rules:
            chunk = apply_rules(chunk, rules, hits)
        return clean_text(chunk, trace=trace)

    if markers:
        parts = []
        had_text = has_text = False
        for protected, group in groupby(body.split('\n'), lambda line: line.strip() in markers):
            chunk = '\n'.join(group)
            if protected:
                parts.append(chunk)
                continue
            result = clean_chunk(chunk)
            if any(line.strip() in markers for line in result.splitlines()):
                raise ReviewError("替换结果与内嵌插图标记冲突，请修改规则")
            had_text |= bool(chunk.strip())
            has_text |= bool(result.strip())
            if result or not chunk.strip():
                parts.append(chunk if result.strip() == chunk.strip() else result)
        cleaned = '\n'.join(parts)
        empty_after = had_text and not has_text
    else:
        cleaned = clean_chunk(body)
        empty_after = bool(body.strip()) and not cleaned.strip()
    after = raw if empty_after or cleaned.strip() == body.strip() else head + cleaned
    return after, empty_after


def _edition(raw, after, rule_revision):
    return _sha(_sha(raw) + _sha(after) + rule_revision)


def _proposal(directory, chapter, raw, config, trace=None):
    filename = cache_key_of(chapter['url']) + '.cache'
    base, origin = rule_original(directory, filename, raw)
    hits = [0] * len(config['rules'])
    after, retained = _transform(base, chapter, config['rules'], hits, trace)
    if trace is not None:
        trace[:0] = [f"自定义规则 {i}（命中 {n} 处）" for i, n in enumerate(hits, 1) if n]
    if retained:
        after = raw
    elif isinstance(origin, dict):
        # Reapplying an edited source rule starts from its first original.
        # Replay only the boundary lines explicitly confirmed on this edition.
        from .chapter_edges import trim_edges
        after = trim_edges(after, chapter, origin["edges"])
    return after, retained, hits, origin


def _scan(directory, chapters, kept, config):
    rows, failed, promotions = [], [], []
    total_review = scanned = auto_retained = 0
    revision = hashlib.sha256(json.dumps([Path(directory).name, sorted(kept), config["revision"]]).encode())
    feedback = [dict(index=i, hits=0, chapters=0) for i in range(1, len(config["rules"]) + 1)]
    uses_rules = bool(config["rules"])
    paths = Counter(cache_key_of(ch['url']) for ch in chapters
                    if isinstance(ch, dict) and isinstance(ch.get('url'), str) and ch['url'])
    for index, ch in enumerate(chapters, 1):
        url = ch.get('url') if isinstance(ch, dict) else None
        name = str(ch.get('name') or '') if isinstance(ch, dict) else ''
        markers = sorted(image_markers(ch)) if isinstance(ch, dict) else []
        revision.update(json.dumps([index, url, name, markers], ensure_ascii=False).encode())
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
        ident = chapter_id(ch)
        try:
            after, empty_after, hits, origin = _proposal(directory, ch, raw, config)
        except (ValueError, OSError) as exc:
            failed.append(dict(index=index, reason=str(exc)))
            continue
        scanned += 1
        uses_rules |= origin is not None
        for result, count in zip(feedback, hits):
            result["hits"] += count
            result["chapters"] += int(bool(count))
        advice = review_chapter(name, raw)
        auto_retained += int(empty_after)
        if advice:
            total_review += 1
            if len(promotions) < 100:
                promotions.append(dict(index=index, name=name, **advice))
        version = _edition(raw, after, config["revision"])
        revision.update(version.encode())
        if raw == after and ident not in kept and not advice and not empty_after:
            continue
        if paths[cache_key_of(url)] > 1:
            failed.append(dict(index=index, reason="多个目录项共用一份章节缓存，请先核对目录"))
            continue
        removed, samples = 0, []
        if raw != after:
            left = [line.strip() for line in raw.splitlines() if line.strip()]
            right = [line.strip() for line in after.splitlines() if line.strip()]
            for tag, a, b, c, d in SequenceMatcher(None, left, right).get_opcodes():
                if tag == "delete":
                    removed += b - a
                    samples.extend(line[:80] for line in left[a:min(b, a + 3 - len(samples))])
                elif tag == "replace":
                    removed += max(0, (b - a) - (d - c))
        rows.append(dict(id=ident, index=index, name=name, version=version, kept=ident in kept,
                         changed=raw != after, review_reason=("清洗会移除全部正文，已自动保留整章原文。" if empty_after
                                                           else advice['reason'] if advice else ''), removed_lines=removed,
                         removed_chars=max(0, len(raw) - len(after)), samples=samples))
    report = dict(scanned=scanned, chapters=len(chapters), already_clean=scanned - sum(r["changed"] for r in rows),
                  review_count=total_review, auto_retained_count=auto_retained, review_items=promotions, review_truncated=total_review > len(promotions),
                  failed=failed, revision=revision.hexdigest(), rules_revision=config["revision"],
                  rule_feedback=feedback, requires_revision=uses_rules)
    return rows, report


def chapter_diff(directory, chapters, ident, version, page, *, state=None):
    scope = RuleScope.for_book(directory, state)
    config = scope.describe(scope.read())
    match = [c for c in chapters if isinstance(c, dict) and isinstance(c.get("url"), str) and c["url"] and chapter_id(c) == ident]
    if len(match) != 1:
        raise ReviewError("目录已变化，请重新预览", 409)
    try:
        raw = _read(directory, match[0])
    except (OSError, UnicodeError) as exc:
        raise ReviewError("章节已变化，请重新预览", 409) from exc
    trace = []
    try:
        after, _, _, _ = _proposal(directory, match[0], raw, config, trace)
    except (ValueError, OSError) as exc:
        raise ReviewError("章节原文或规则无法核对，请重新预览", 409) from exc
    if version != _edition(raw, after, config["revision"]):
        raise ReviewError("章节已变化，请重新预览", 409)
    return edition_diff(raw, after, page, trace)


def edition_diff(raw, after, page, trace):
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


def reclean(directory, chapters, *, dry, revision=None, keep=None, state=None):
    scope = RuleScope.for_book(directory, state)
    with _LOCKS[hash(str(directory)) % len(_LOCKS)], ExitStack() as guards:
        if not dry:
            guards.enter_context(catalog_change(scope.directory.parent))
        if not dry:
            # Pin every reviewed cache, including missing ones, across preflight and
            # publication. Downloads and recovery use these same reentrant stripes.
            locks = {text_write_lock(scope.directory / (cache_key_of(ch["url"]) + ".cache"))
                     for ch in chapters if isinstance(ch, dict) and isinstance(ch.get("url"), str) and ch["url"]}
            for lock in sorted(locks, key=id):
                guards.enter_context(lock)
        config = scope.describe(scope.read())
        old = kept_ids(directory)
        rows, report = _scan(directory, chapters, old, config)
        if not dry and not revision and report["requires_revision"]:
            raise ReviewError("请先预览当前替换规则，再确认清洗", 409)
        if revision is not None and revision != report["revision"]:
            raise ReviewError("正文、目录、替换规则或保留设置已变化，请重新预览", 409)
        owners = {row['id'] for row in rows}
        selected = old
        if keep is not None:
            if (dry or not revision or not isinstance(keep, list)
                    or any(not isinstance(i, str) or i not in owners for i in keep)):
                raise ReviewError("保留章节与此次预览不匹配")
            selected = old.difference(owners).union(keep)
        if revision and not dry and report['failed']:
            raise ReviewError("部分章节无法核对，请重新预览后处理", 409)
        applying = [row for row in rows if row['id'] not in selected and row['changed']]
        batch = None
        if not dry and applying:
            db = guards.enter_context(cleaning_batches.store(directory, create=True))
            origins = {}

            def editions():
                for row in applying:
                    chapter = chapters[row['index'] - 1]
                    raw = _read(directory, chapter)
                    after, _, _, origin = _proposal(directory, chapter, raw, config)
                    if _edition(raw, after, config["revision"]) != row['version']:
                        raise ReviewError("扫描后正文已变化，请重新预览", 409)
                    origins[row['id']] = origin
                    yield row, raw, after

            batch = cleaning_batches.prepare(db, editions())
            snapshots = {r['id']: r for r in cleaning_batches.chapters(db, batch)[1]}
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
        for row in applying:
            if not dry:
                ident = row['id']
                snapshot = snapshots[ident]
                cleaning_batches.mark(db, batch, ident, 'writing')
                try:
                    ch = chapters[row['index'] - 1]
                    raw = cleaning_batches.read_edition(db, snapshot['before_sha256'])
                    after = cleaning_batches.read_edition(db, snapshot['after_sha256'])
                    origin = origins[ident]
                    save_cleaned_cache(directory, cache_key_of(ch['url']) + '.cache', raw, after,
                                       track_rules=bool(config["rules"]) or origin is not None, origin=origin)
                except (OSError, ValueError) as exc:
                    cleaning_batches.mark(db, batch, ident, 'failed', str(exc))
                    report['failed'].append(dict(index=row['index'], reason=str(exc)))
                    continue
                cleaning_batches.mark(db, batch, ident, 'applied')
            changed += 1
            removed_lines += row['removed_lines']
            removed_chars += row['removed_chars']
            samples.extend(row['samples'][:3-len(samples)])
        report.update(ok=True, dry_run=dry, batch_id=batch, changed=changed, removed_lines=removed_lines, removed_chars=removed_chars,
                      samples=samples, kept_count=len(selected & owners))
        if dry:
            report['candidates'] = [{k:v for k,v in row.items() if k != 'samples'} for row in rows]
        return report
