"""Stream chapter metadata and canonical UTF-8/LF cache bytes from an immutable local TXT."""

import hashlib
import re
import stat
from collections.abc import Iterator
from itertools import chain
from pathlib import Path
from re import _compiler, _parser
from typing import BinaryIO

from .local_books import _LEGACY_HEADING, _default_heading, _txt_encoding

_BLOCK = 64 * 1024
_MAX_TITLE_CHARS = 120  # Same candidate limit as the original TXT importer.
_MAX_PATTERN_CHARS = 256
_MAX_MATCH_WORK = 16_000_000  # Shared across all candidate lines in one custom scan.
_ATOMS = {_parser.LITERAL, _parser.NOT_LITERAL, _parser.ANY, _parser.IN}


def _custom_matcher(pattern):
    """Propagate reachable character offsets. Only single-character atoms go to re.

    Use CPython's parser for Python character classes/escapes. No user-controlled
    sequence, alternation or nested repetition is ever run by its backtracker.
    """
    if not isinstance(pattern, str) or len(pattern) > _MAX_PATTERN_CHARS or not pattern.strip():
        raise ValueError(f'自定义标题正则不能为空且最多 {_MAX_PATTERN_CHARS} 个字符')
    try:
        tree = _parser.parse(pattern, 0)
    except (re.error, OverflowError, RecursionError, ValueError) as error:
        raise ValueError(f'标题正则无效：{error}') from error

    remaining = _MAX_MATCH_WORK

    def charge(count):
        nonlocal remaining
        remaining -= count
        if remaining < 0:
            raise ValueError('自定义标题正则匹配工作量超限，请简化规则')

    def sequence(nodes):
        steps = [step(op, arg) for op, arg in nodes]

        def advance(text, positions):
            for apply in steps:
                if not positions:
                    break
                charge(1)
                positions = apply(text, positions)
            return positions

        return advance

    def atom(op, arg, minimum, maximum):
        # This subprogram contains exactly one literal, dot or character class,
        # optionally repeated. Its greedy match gives the last possible end.
        node = _parser.SubPattern(tree.state, [(op, arg)])
        if (minimum, maximum) != (1, 1):
            node = _parser.SubPattern(tree.state, [(_parser.MAX_REPEAT, (minimum, maximum, node))])
        match = _compiler.compile(node, tree.state.flags).match

        def advance(text, positions):
            ends = set()
            charge(len(positions))
            for start in positions:
                hit = match(text, start)
                if hit is not None:
                    first, last = start + minimum, hit.end()
                    charge(last - first + 1)
                    ends.update(range(first, last + 1))
            return ends

        return advance

    def step(op, arg):
        if op in _ATOMS:
            return atom(op, arg, 1, 1)
        if op is _parser.SUBPATTERN:
            _, add_flags, del_flags, inner = arg
            if add_flags or del_flags:
                raise ValueError('标题正则不支持局部分组标志')
            return sequence(inner)
        if op is _parser.BRANCH:
            branches = [sequence(branch) for branch in arg[1]]

            def alternatives(text, positions):
                return set().union(*(branch(text, positions) for branch in branches))

            return alternatives
        if op is _parser.AT:
            if arg in (_parser.AT_BEGINNING, _parser.AT_BEGINNING_STRING):
                return lambda text, positions: positions & {0}
            if arg in (_parser.AT_END, _parser.AT_END_STRING):
                return lambda text, positions: positions & {len(text)}
        if op in (_parser.MIN_REPEAT, _parser.MAX_REPEAT):
            minimum, maximum, inner = arg
            if minimum > _MAX_TITLE_CHARS or (maximum != _parser.MAXREPEAT and maximum > _MAX_TITLE_CHARS):
                raise ValueError(f'标题正则显式重复次数最多 {_MAX_TITLE_CHARS}')
            if len(inner) == 1 and inner[0][0] in _ATOMS:
                return atom(*inner[0], minimum, maximum)
            if (minimum, maximum) == (0, 1):
                optional = sequence(inner)
                return lambda text, positions: positions | optional(text, positions)
            raise ValueError('标题正则只允许对单个字符或字符组重复，复合分组只支持可选量词')
        raise ValueError('标题正则仅支持字符、字符组、分组、分支、行首行尾和简单量词')

    if tree.state.flags & ~(re.IGNORECASE | re.ASCII | re.UNICODE):
        raise ValueError('标题正则仅支持全局忽略大小写或 ASCII 标志')
    advance = sequence(tree)
    return lambda text: len(text) in advance(text, {0})


def default_signatures(path: str | Path, *, heading_version: int = 2) -> Iterator[tuple[int, str, str]]:
    """Yield (start_line, legacy name, SHA-256 hex of canonical UTF-8/LF body bytes).

    Body size and physical line length are unrestricted. Working storage for
    body text is bounded by the read block, even for one headingless chapter.
    Consecutive headings are retained as metadata for the legacy combined name.
    """
    for chapter in iter_txt_sections(path, _heading_version=heading_version):
        yield chapter['start_line'], chapter['name'], chapter['sha256']


def _line_tail(source):
    while part := source.readline(_BLOCK):
        yield part
        if part.endswith('\n'):
            break


def _streamed_line(source, first):
    # Already too long to be a heading. Consume the rest directly as body.
    stripped = first.strip()
    if len(stripped) > _MAX_TITLE_CHARS:
        return stripped[:_MAX_TITLE_CHARS + 1], chain((first,), _line_tail(source))

    # A multi-MiB line of padding around a short heading still matches the
    # importer after strip(). Keep only a bounded prefix and the last trimmed
    # candidate. Replay this line from the same stream only if it becomes body.
    tail_start = source.tell()
    limit = _MAX_TITLE_CHARS + 1
    prefix = candidate = ''
    for part in chain((first,), _line_tail(source)):
        if len(candidate) == limit:
            continue
        if not prefix:
            part = part.lstrip()
        meaningful = part.rstrip()
        if meaningful:
            candidate = (prefix + meaningful[:limit])[:limit]
        prefix += part[:limit - len(prefix)]

    def replay():
        yield first
        source.seek(tail_start)
        yield from _line_tail(source)

    return candidate, replay()


def _lines(source):
    while line := source.readline(_BLOCK):
        if len(line) == _BLOCK and not line.endswith('\n'):
            yield _streamed_line(source, line)
        else:
            yield line.strip(), (line,)


class _StreamedBody:
    def __init__(self, output):
        self.digest = hashlib.sha256()
        self.excerpt = ''
        self.output = output
        if output is not None:
            output.seek(0)
            output.truncate(0)

    def append(self, text):
        if len(self.excerpt) < 100:
            fragment = text if self.excerpt else text.lstrip()
            self.excerpt += fragment[:100 - len(self.excerpt)]

        data = text.encode('utf-8')
        self.digest.update(data)
        if self.output is not None:
            pending = memoryview(data)
            while pending:
                written = self.output.write(pending)
                if written is None or not 0 < written <= len(pending):
                    raise OSError('未能完整写入 TXT 章节暂存流')
                pending = pending[written:]

    def section(self, start_line, name):
        if self.output is not None:
            self.output.flush()
            self.output.seek(0)
        return {'name': name, 'start_line': start_line, 'sha256': self.digest.hexdigest(),
                'excerpt': self.excerpt.rstrip()}


def iter_txt_sections(path: str | Path, rule: dict | None = None, *,
                      output: BinaryIO | None = None, _heading_version: int = 2) -> Iterator[dict]:
    """Stream {name, start_line, sha256, excerpt} for each nonempty chapter.

    Use None or {"kind": "default"} for built-in headings, or
    {"kind": "custom", "pattern": ...} to full-match stripped heading candidates.
    start_line is the 1-based first heading line (or first nonblank preface line).
    Decoding follows the legacy importer. Regex work is bounded per scan.
    sha256 covers exactly the emitted UTF-8 bytes with LF newlines on every host.
    excerpt uses normalized text: content.lstrip()[:100].rstrip().

    Optional output is a caller-owned seekable binary scratch stream. At each
    yield it contains just this chapter's bytes, flushed and rewound. Copy them
    before advancing. The next chapter truncates and reuses the same stream.
    The last chapter stays readable after exhaustion or generator close.
    """
    if rule is None or rule == {'kind': 'default'}:
        is_heading = _LEGACY_HEADING.fullmatch if _heading_version == 1 else _default_heading
    elif isinstance(rule, dict) and rule.get('kind') == 'custom' and rule.keys() == {'kind', 'pattern'}:
        is_heading = _custom_matcher(rule['pattern'])
    else:
        raise ValueError('请选择默认规则或输入自定义标题表达式')
    path = Path(path)
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError('请选择普通 TXT 文件')
    headings = []
    heading_start = start_line = 0
    name = '正文'
    body = None
    with path.open(encoding=_txt_encoding(path), newline=None) as source:
        for line_no, (stripped, parts) in enumerate(_lines(source), 1):
            if stripped and len(stripped) <= _MAX_TITLE_CHARS and is_heading(stripped):
                if not headings:
                    heading_start = line_no
                headings.append(stripped)
                continue
            if not stripped and (headings or body is None):
                continue
            if headings or body is None:
                if body is not None:
                    yield body.section(start_line, name)
                start_line = heading_start if headings else line_no
                name = ' · '.join(headings) if headings else '正文'
                headings.clear()
                body = _StreamedBody(output)
            for part in parts:
                body.append(part)

    if body is None:
        raise ValueError('文件没有可阅读的正文')
    for heading in headings:
        body.append('\n')
        body.append(heading)
    yield body.section(start_line, name)
