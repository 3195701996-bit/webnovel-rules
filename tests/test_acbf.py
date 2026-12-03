from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from engine.manga import acbf
from engine.manga.local_cbz import prepare_archive

SAMPLE = Path(__file__).parent / 'fixtures/acbf/harbour.cbz'


def test_publishers_bind_by_member_and_keep_original(tmp_path):
    original = SAMPLE.read_bytes()
    with prepare_archive(tmp_path, 'harbour.cbz', BytesIO(original)) as (stage, _, info):
        assert original == (stage / 'original.cbz').read_bytes()
        assert info['page_direction'] == 'rtl'
        metadata = acbf.chapter_data(stage / info['chapters'][0]['id'])
        assert metadata['languages'] == ['en', 'zh']
        pages = metadata['pages']
        assert [b['x'] for b in pages['1']['frames']] == [0, 0, .5]
        assert [b['y'] for b in pages['1']['frames']] == [.5, 0, 0]
        assert pages['2']['layers']['zh'][0]['text'] == '蓝灯已亮。'
        assert pages['3']['frames'] == []
        assert not pages['1']['layers']


def document(xml, *, extra=False):
    data = BytesIO()
    with ZipFile(data, 'w') as z:
        z.writestr('edition/notes.acbf', xml)
        if extra:
            z.writestr('other.acbf', xml)
    data.seek(0)
    with ZipFile(data) as z:
        return acbf.read_document(z)


def test_untrusted_or_ambiguous_metadata_is_optional():
    xml = '<ACBF xmlns="http://www.acbf.info/xml/acbf/1.1"><body><page><image href="1.png"/></page></body></ACBF>'
    for invalid in ('<ACBF', '<!DOCTYPE ACBF>'+xml, ' ' * (acbf.MAX_XML+1), xml.replace('acbf.info', 'example.org')):
        assert document(invalid) == ({}, {}, '')
    assert document(xml, extra=True) == ({}, {}, '')
    for ref in ('../outside.png', '%2e%2e/outside.png', 'https://example.invalid/1.png', '#inline', 'zip:elsewhere'):
        assert not document(xml.replace('1.png', ref))[0]
    assert list(document(xml)[0]) == ['edition/1.png']
    duplicate = xml.replace('</page>', '</page><page><image href="1.png"/></page>')
    assert document(duplicate)[0]['edition/1.png'] is None


def test_plain_cbz_uses_existing_reader(tmp_path):
    data = BytesIO()
    with ZipFile(SAMPLE) as src, ZipFile(data, 'w') as z:
        for name in src.namelist():
            if not name.endswith('.acbf'):
                z.writestr(name, src.read(name))
    data.seek(0)
    with prepare_archive(tmp_path, 'ordinary.cbz', data) as (stage, _, info):
        assert not (stage / info['chapters'][0]['id'] / acbf.FILENAME).exists()
        assert info['chapters'][0]['download_page_count'] == 3


def test_polygon_and_language_limits_are_local_to_the_page(tmp_path):
    from zipfile import ZipInfo

    frames = '<frame points="0,0 30,0 30,40 0,40"/>'
    area = '<text-area points="0,0 30,0 30,40 0,40"><p>Hello <strong>again</strong>.</p></text-area>'
    xml = ('<ACBF xmlns="http://www.acbf.info/xml/acbf/1.1"><meta-data><book-info><languages>'
           '<text-layer lang="EN" show="false"/></languages></book-info></meta-data><body><page>'
           '<image href="1.png"/><text-layer lang="en">'+area+'</text-layer>'+frames+'</page></body></ACBF>')

    def parsed(source):
        return acbf.page_data(document(source), ZipInfo('edition/1.png'), (40,40))

    page = parsed(xml)
    assert len(page['frames']) == 1
    assert page['layers']['en'][0]['text'] == 'Hello again.'
    assert not page['layers']['en'][0]['overlay']
    for bad in (frames * 65, '<frame points="0,0 30,35 0,40 40,0"/>', '<frame points="1,1 1,1 10,10"/>'):
        assert not parsed(xml.replace(frames, bad))['frames']
    assert not parsed(xml.replace(area, area * 65))['layers']
    (tmp_path / acbf.FILENAME).write_text('[]')
    assert acbf.chapter_data(tmp_path) == {}
