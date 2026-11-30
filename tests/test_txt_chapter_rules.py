"""#067 synthetic survey and work notes. All inputs are under pytest's tmp_path."""

import codecs
import filecmp
import hashlib
import io
import os
import re
import shutil
from contextlib import closing

import pytest

from engine import txt_chapter_rules as rules
from engine.txt_chapter_rules import default_signatures, iter_txt_sections

# Initial blanks, repeated names, adjacent volume/chapter headings, mixed line
# endings, CJK indentation and an orphan heading mirror the original importer.
SURVEY = (' \r\n  外业手记 🧭\r\n'
          '第一卷 山区测绘\r\n\r第十二章 基线\n\n'
          '　　架设仪器。  \r\n\t复核记录。\r\n\r\n'
          '第12．5节 高差\r\n读数已核对。\r'
          '番外：工作复盘\n记录归档。\n'
          '番外：工作复盘\n补记控制点。\n 尾声 \n')
EXPECTED = [
    (2, '正文', '  外业手记 🧭\n'),
    (3, '第一卷 山区测绘 · 第十二章 基线', '　　架设仪器。  \n\t复核记录。\n\n'),
    (10, '第12．5节 高差', '读数已核对。\n'),
    (12, '番外：工作复盘', '记录归档。\n'),
    (14, '番外：工作复盘', '补记控制点。\n\n尾声'),
]


def assert_sections(path, rule, expected):
    with io.BytesIO() as scratch:
        sections = iter_txt_sections(path, rule, output=scratch)
        for section, (line, name, body) in zip(sections, expected, strict=True):
            raw = body.encode()
            assert scratch.read() == raw
            assert section == {'name': name, 'start_line': line,
                               'sha256': hashlib.sha256(raw).hexdigest(),
                               'excerpt': body.lstrip()[:100].rstrip()}


@pytest.mark.parametrize(('codec', 'bom'), [
    ('utf-8', b''), ('utf-8', codecs.BOM_UTF8), ('gb18030', b''),
    ('utf-16-le', codecs.BOM_UTF16_LE), ('utf-16-be', codecs.BOM_UTF16_BE),
    ('utf-32-le', codecs.BOM_UTF32_LE), ('utf-32-be', codecs.BOM_UTF32_BE),
])
def test_default_legacy_output_and_original_bytes(tmp_path, codec, bom):
    source = tmp_path / '测绘工作手记.txt'
    raw = bom + SURVEY.encode(codec)
    source.write_bytes(raw)
    assert_sections(source, {'kind': 'default'}, EXPECTED)
    assert source.read_bytes() == raw
    assert list(tmp_path.iterdir()) == [source]


def test_custom_full_line_matching_and_rule_changes(tmp_path):
    source = tmp_path / '控制点.txt'
    source.write_text('测段 1.2\n高差。\n提到测段 2 的记录。\n'
                      '  测段 1.2  \n坐标。\n番外：复核\n复核完成。', encoding='utf-8')
    pattern = r'^(?:测段\s+\d+(?:\.\d+)?|番外：[^ ]+)$'
    rule = {'kind': 'custom', 'pattern': pattern}
    assert_sections(source, rule, [
        (1, '测段 1.2', '高差。\n提到测段 2 的记录。\n'),
        (4, '测段 1.2', '坐标。\n'),
        (6, '番外：复核', '复核完成。'),
    ])
    # The last section retains the same transaction signature despite the new ordinal.
    last = list(iter_txt_sections(source, rule))[-1]
    assert list(default_signatures(source))[-1] == (last['start_line'], last['name'], last['sha256'])


@pytest.mark.parametrize('pattern', [
    r'(?i)^(work|测段)\s*[0-9]{1,3}(?:[.．]\d+)?$',
    r'^测?测{1,3}测*段$', r'^测(?:段|点位)?[零一二]{1,2}$',
    r'[^\s测]+?', r'^\w+\d*$', r'^测段|工作$',
])
def test_supported_syntax_matches_fullmatch_on_notes(tmp_path, pattern):
    source = tmp_path / '候选行.txt'
    for title in ('WoRk 120', '测段3.2', '测测测段', '测点位一二', '水准', '测段', '工作', '测段余行'):
        # A >120-character body always remains body, regardless of the custom pattern.
        body = '复核控制点。' * 25
        source.write_text(f'{title}\n{body}', encoding='utf-8')
        chapter, = iter_txt_sections(source, {'kind': 'custom', 'pattern': pattern})
        assert chapter['name'] == (title if re.fullmatch(pattern, title) else '正文')


@pytest.mark.parametrize('pattern', [
    '', ' ' * 5, '测' * 257, r'(测+)+', r'(?:测|测段)*', r'(测)\1', r'(?=测)测',
    r'测{100000000000}', '[测', None, 7,
])
def test_unsupported_regex_fails_before_open(tmp_path, pattern):
    with pytest.raises(ValueError):
        next(iter_txt_sections(tmp_path / '未读取.txt', {'kind': 'custom', 'pattern': pattern}))


@pytest.mark.parametrize('raw', [
    b'', b' \t\r\n', '第一章 复测\n尾声\n'.encode(),
    b'\xff\xfe\x11', b'work\x00notes',
])
def test_reject_unreadable_input(tmp_path, raw):
    source = tmp_path / '工作手记.txt'
    source.write_bytes(raw)
    with pytest.raises(ValueError):
        list(iter_txt_sections(source))


def test_gb18030_detection_after_first_block(tmp_path):
    source = tmp_path / '编码.txt'
    # First UTF-8 decode error occurs well beyond the first probe block.
    prefix = 'datum log\n' * 7500
    source.write_bytes((prefix + '第一章 复测\n归档。').encode('gb18030'))
    assert_sections(source, None, [(1, '正文', prefix), (7501, '第一章 复测', '归档。')])


def test_candidate_length_bound_and_headingless_body(tmp_path):
    source = tmp_path / '仪器.txt'
    short = '测' * 120
    long = '测' * 121
    source.write_text(f'\n{short}\n{long}\n\n归档。', encoding='utf-8')
    assert_sections(source, {'kind': 'custom', 'pattern': '测+'}, [(2, short, f'{long}\n\n归档。')])
    assert_sections(source, None, [(2, '正文', f'{short}\n{long}\n\n归档。')])


def test_scan_releases_chapters_and_closes_early(tmp_path, monkeypatch):
    source = tmp_path / '分幅测绘.txt'
    count = 4096
    with source.open('w', encoding='utf-8') as dest:
        for index in range(count):
            dest.write(f'第{index + 1}章 复测\n点位复核。\n')
    # The detector uses bounded block reads. The separate chapter pass should
    # have read exactly one heading/body pair ahead when it yields chapter one.
    opened = []
    original_open = type(source).open

    class Reader:
        def __init__(self, base):
            self.base = base
            self.lines_read = 0

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.base.close()

        def read(self, size):
            assert 0 < size <= 65536
            return self.base.read(size)

        def readline(self, size):
            assert 0 < size <= rules._BLOCK
            self.lines_read += 1
            return self.base.readline(size)

    def tracked_open(path, *args, **kwargs):
        reader = Reader(original_open(path, *args, **kwargs))
        opened.append(reader)
        return reader

    monkeypatch.setattr(type(source), 'open', tracked_open)
    with closing(iter_txt_sections(source)) as chapters:
        assert next(chapters)['name'] == '第1章 复测'
        assert opened[-1].lines_read == 4
    assert all(reader.base.closed for reader in opened)
    assert sum(1 for _ in iter_txt_sections(source)) == count


def test_signature_recognizes_padded_heading_and_preserves_long_body(tmp_path, monkeypatch):
    monkeypatch.setattr(rules, '_BLOCK', 8)
    source = tmp_path / '行边界.txt'
    padding = '　' * 300
    raw_body = '第1章' + padding + '记录。'  # internal padding makes this body
    source.write_bytes((f'{padding}\r\n{padding}第1卷 外业{padding}\r\n'
                        f'第一章 水准{padding}\r\n{raw_body}\r\n'
                        f'{padding}\n尾声{padding}').encode('utf-16'))
    expected = raw_body + '\n' + padding + '\n\n尾声'
    assert list(default_signatures(source)) == [
        (2, '第1卷 外业 · 第一章 水准', hashlib.sha256(expected.encode()).hexdigest()),
    ]


@pytest.mark.parametrize(('origin_eol', 'destination_eol'), [('\r\n', '\n'), ('\n', '\r\n')],
                         ids=['Windows-to-Android', 'Android-to-Windows'])
def test_migrated_legacy_cache_has_canonical_default_signature(tmp_path, monkeypatch, origin_eol, destination_eol):
    from engine.app_utils import cache_key_of
    from engine.local_books import _import_txt

    origin = tmp_path / 'origin'
    origin.mkdir()
    source = origin / 'original.txt'
    raw_source = SURVEY.encode('utf-16')
    source.write_bytes(raw_source)
    identity = hashlib.sha256(raw_source).hexdigest()
    # Legacy text-mode cache writes used the importing host's newline.
    real_open = type(source).open

    def legacy_open(path, mode='r', **kwargs):
        if path.suffix == '.cache' and mode in ('w', 'a'):
            kwargs['newline'] = origin_eol
        return real_open(path, mode, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(type(source), 'open', legacy_open)
        legacy = _import_txt(source, origin, identity)
    destination = shutil.copytree(origin, tmp_path / 'destination')
    source = destination / 'original.txt'
    monkeypatch.setattr(os, 'linesep', destination_eol)
    monkeypatch.setattr(rules, '_BLOCK', 5)
    preview = list(iter_txt_sections(source))
    scratch = io.BytesIO(b'stale scratch data' * 100)
    for section, meta, cached, (line, name, body) in zip(
            iter_txt_sections(source, {'kind': 'default'}, output=scratch), preview, legacy, EXPECTED, strict=True):
        # The old file keeps its original bytes on migration; the default
        # signature and newly staged bytes represent that chapter with LF.
        legacy_raw = (destination / (cache_key_of(cached['url']) + '.cache')).read_bytes()
        canonical = body.encode()
        assert legacy_raw == body.replace('\n', origin_eol).encode()
        assert legacy_raw.replace(b'\r\n', b'\n') == canonical
        assert scratch.tell() == 0
        assert scratch.read() == canonical
        assert section == meta == {'name': name, 'start_line': line,
                                   'sha256': hashlib.sha256(canonical).hexdigest(),
                                   'excerpt': body.lstrip()[:100].rstrip()}
        if origin_eol == '\r\n':
            assert hashlib.sha256(legacy_raw).hexdigest() != section['sha256']
    assert scratch.getvalue() == canonical
    assert [(s['start_line'], s['name'], s['sha256']) for s in preview] == list(default_signatures(source))
    assert hashlib.sha256(source.read_bytes()).hexdigest() == identity


def test_custom_chapter_urls_survive_host_newline_change(tmp_path, monkeypatch):
    from engine.txt_catalog import _chapter_url

    raw = '测段 1\r\n  校核北侧断面。  \r\n\r\n测段 2\r\n复测标高。\r\n'.encode('gb18030')
    identity = hashlib.sha256(raw).hexdigest()
    source = tmp_path / '断面手记.txt'
    source.write_bytes(raw)
    rule = {'kind': 'custom', 'pattern': r'测段 \d+'}
    expected = [(1, '测段 1', '  校核北侧断面。  \n\n'), (4, '测段 2', '复测标高。\n')]
    expected_urls = [_chapter_url(identity, (line, name, hashlib.sha256(body.encode()).hexdigest()))
                     for line, name, body in expected]
    for host_eol in ('\r\n', '\n'):
        monkeypatch.setattr(os, 'linesep', host_eol)
        assert_sections(source, rule, expected)
        assert [_chapter_url(identity, (row['start_line'], row['name'], row['sha256']))
                for row in iter_txt_sections(source, rule)] == expected_urls
    assert source.read_bytes() == raw


def test_streamed_large_custom_chapter_and_default_round_trip(tmp_path):
    source = tmp_path / '外业断面日志.txt'
    first = tmp_path / '测段一.reference'
    second = tmp_path / '测段二.reference'
    fallback = tmp_path / '整本.reference'
    block = b'station datum survey log ' * 2048
    pad = b' ' * (2 * rules._BLOCK)
    text = '复测 🧭  控制点。\n'
    short = '  高差复核完成。'.encode()
    with source.open('wb') as raw, first.open('wb') as body, fallback.open('wb') as whole:
        # Long padded custom heading. Under the default rule all rows are body.
        title = pad + '测段 1'.encode() + pad
        raw.write(title + b'\r\n')
        whole.write(title + b'\n')
        raw.write(pad + text.replace('\n', '\r').encode())
        normalized = pad + text.encode()
        body.write(normalized)
        whole.write(normalized)
        for _ in range(192):  # A single physical line over 9 MiB.
            raw.write(block)
            body.write(block)
            whole.write(block)
        raw.write(b'\r\n' + '测段 2'.encode() + b'\r' + short)
        body.write(b'\n')
        whole.write(b'\n' + '测段 2'.encode() + b'\n' + short)
    second.write_bytes(short)
    assert first.stat().st_size > 8 * 1024 * 1024
    rule = {'kind': 'custom', 'pattern': r'测段 \d+'}
    before = set(tmp_path.iterdir())
    preview = list(iter_txt_sections(source, rule))
    assert set(tmp_path.iterdir()) == before
    assert [(s['name'], s['start_line']) for s in preview] == [('测段 1', 1), ('测段 2', 4)]
    assert preview[0]['excerpt'] == (text + block.decode())[:100].rstrip()

    with (tmp_path / 'reusable.tmp').open('w+b') as scratch:
        for meta, section, expected in zip(preview, iter_txt_sections(source, rule, output=scratch),
                                           (first, second), strict=True):
            assert section == meta
            assert scratch.tell() == 0
            copy = tmp_path / (section['name'] + '.cache')
            with copy.open('wb') as dest:
                shutil.copyfileobj(scratch, dest, length=rules._BLOCK)
            assert filecmp.cmp(copy, expected, shallow=False)
            with copy.open('rb') as dest:
                assert hashlib.file_digest(dest, 'sha256').hexdigest() == section['sha256']

        old, = iter_txt_sections(source, {'kind': 'default'}, output=scratch)
        assert (old['name'], old['start_line']) == ('正文', 1)
        assert old['excerpt'] == '测段 1'
        assert list(default_signatures(source)) == [(1, '正文', old['sha256'])]
        restored = tmp_path / '默认分章.cache'
        with restored.open('wb') as dest:
            shutil.copyfileobj(scratch, dest, length=rules._BLOCK)
        assert filecmp.cmp(restored, fallback, shallow=False)
        with restored.open('rb') as dest:
            assert hashlib.file_digest(dest, 'sha256').hexdigest() == old['sha256']


def test_streaming_handles_short_writes_and_fails_on_stalled_output(tmp_path):
    source = tmp_path / '水准点.txt'
    source.write_bytes('复测控制点。'.encode())

    class PartialWriter(io.BytesIO):
        limit = 3

        def write(self, data):
            return super().write(data[:self.limit])

    output = PartialWriter()
    with closing(iter_txt_sections(source, output=output)) as sections:
        section = next(sections)
    assert section['sha256'] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert output.read() == source.read_bytes()
    output.limit = 0
    with pytest.raises(OSError, match='暂存流'):
        next(iter_txt_sections(source, output=output))


@pytest.mark.parametrize('emit', [True, False])
def test_regex_budget_can_fail_after_a_completed_chapter(tmp_path, monkeypatch, emit):
    source = tmp_path / '测段日志.txt'
    source.write_text('测段 1\n北侧复测。\n测段 2\n' + '测点待核。\n' * 100, encoding='utf-8')
    monkeypatch.setattr(rules, '_MAX_MATCH_WORK', 100)
    stream = io.BytesIO() if emit else None
    rule = {'kind': 'custom', 'pattern': r'测段 \d+'}
    with closing(iter_txt_sections(source, rule, output=stream)) as sections:
        assert next(sections)['name'] == '测段 1'
        if stream is not None:
            assert stream.read() == '北侧复测。\n'.encode()
        with pytest.raises(ValueError, match='工作量'):
            next(sections)
