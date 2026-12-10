from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

from PIL import Image, ImageDraw

import pytest

from engine.manga import acbf, panel_edits
from engine.manga.local_cbz import prepare_archive, publish_archive
from test_acbf import SAMPLE
from panel_artwork import sheet


def plain_cbz(count=2):
    buf = BytesIO()
    with ZipFile(buf, 'w') as archive:
        archive.comment = b'press copy'
        for number in range(1, count + 1):
            raw = sheet(number)
            if number == 1:
                with Image.open(BytesIO(raw)) as im:
                    # Adjacent ochre and purple scenes intentionally have no separating gutter.
                    ImageDraw.Draw(im).rectangle((603, 25, 1150, 390), fill='#865998')
                    out = BytesIO()
                    im.save(out, 'PNG')
                    raw = out.getvalue()
            archive.writestr(ZipInfo(f'海港/{number}.png'), raw, compress_type=ZIP_DEFLATED)
        archive.writestr(ZipInfo('notes.txt'), '编辑手记')
        archive.writestr(ZipInfo('ComicInfo.xml'), '<ComicInfo><Title>海港</Title><Pages>'
                         '<Page Image="0" Bookmark="灯塔"/></Pages></ComicInfo>')
    return buf.getvalue()


def imported(tmp, data):
    with prepare_archive(tmp, '海港.cbz', BytesIO(data)) as (stage, dest, info):
        publish_archive(stage, dest)
    return dest, dest / info['chapters'][0]['id']


@pytest.mark.parametrize('count', [1, 2])
def test_edit_export_and_reimport_without_changing_source(tmp_path, count):
    raw = plain_cbz(count)
    book, chapter = imported(tmp_path, raw)
    state = panel_edits.inspect_page(chapter, 1)
    assert len(state['frames']) == 4
    left, top, right, bottom = state['frames'][0]
    wanted = [[600, top, right, bottom], [left, top, 600, bottom], *state['frames'][1:]]
    edit = {'revision': state['revision'], 'frames': wanted}
    with pytest.raises(ValueError, match='越界'):
        panel_edits.inspect_page(chapter, 1, edit=dict(edit, frames=[[-1, 0, 600, bottom]]))
    saved = panel_edits.inspect_page(chapter, 1, edit=edit)
    assert saved['saved'] and saved['frames'] == wanted
    with pytest.raises(ValueError, match='重新打开'):
        panel_edits.inspect_page(chapter, 1, edit=edit)
    if count > 1:
        second = panel_edits.inspect_page(chapter, 2)
        panel_edits.inspect_page(chapter, 2, edit=dict(revision=second['revision'], frames=second['frames'][::-1]))
    output = BytesIO()
    panel_edits.export(book, output)
    assert (book / 'original.cbz').read_bytes() == raw
    with ZipFile(BytesIO(raw)) as src, ZipFile(output) as copy:
        assert set(copy.namelist()) == set(src.namelist()) | {'reading.acbf'}
        assert src.comment == copy.comment
        assert all(src.read(name) == copy.read(name) for name in src.namelist())
    copy, edited_chapter = imported(tmp_path, output.getvalue())
    assert copy != book
    metadata = acbf.chapter_data(edited_chapter)['pages']
    for box, frame in zip(wanted, metadata['1']['frames'], strict=True):
        l, t, r, b = box
        assert [frame[k] for k in ('x','y','w','h')] == pytest.approx(
            [l/1200,t/1080,(r-l)/1200,(b-t)/1080])
    if count > 1:
        assert len(metadata['2']['frames']) == 4
    with pytest.raises(ValueError, match='出版者分镜'):
        panel_edits.inspect_page(edited_chapter, 1)
    (book / 'original.cbz').write_bytes(SAMPLE.read_bytes())
    with pytest.raises(ValueError, match='不一致'):
        panel_edits.export(book, BytesIO())


def test_stale_edition_and_published_panels(tmp_path):
    _, publisher = imported(tmp_path, SAMPLE.read_bytes())
    with pytest.raises(ValueError, match='出版者分镜'):
        panel_edits.inspect_page(publisher, 1)
    book, chapter = imported(tmp_path, plain_cbz())
    other, another = imported(tmp_path, plain_cbz(1))
    with pytest.raises(ValueError, match='先保存'):
        panel_edits.export(book, BytesIO())
    first = panel_edits.inspect_page(chapter, 1)
    with pytest.raises(ValueError, match='重新打开'):
        panel_edits.inspect_page(another, 1, edit=first)
    panel_edits.inspect_page(chapter, 1, edit=first)
    (other / panel_edits.DRAFT).write_bytes((book / panel_edits.DRAFT).read_bytes())
    with pytest.raises(ValueError, match='重新绑定'):
        panel_edits.export(other, BytesIO())


def test_existing_unframed_dialogue_and_metadata_survive(tmp_path):
    from lxml import etree
    xml = b'''<ACBF xmlns="http://www.acbf.info/xml/acbf/1.1"><meta-data><book-info>
    <coverpage><image href="1.png"/></coverpage></book-info></meta-data><body><page><image href="2.png"/>
    <!-- publisher note --><text-layer lang="en"><text-area points="0,0 60,0 60,80"><p>Morning!</p>
    </text-area></text-layer></page></body></ACBF>'''
    buf = BytesIO()
    with ZipFile(BytesIO(plain_cbz())) as src, ZipFile(buf, 'w') as out:
        for i in src.infolist():
            out.writestr(i, src.read(i))
        out.writestr('海港/story.acbf', xml)
    book, ch = imported(tmp_path, buf.getvalue())
    state = panel_edits.inspect_page(ch, 2)
    panel_edits.inspect_page(ch, 2, edit=state)
    copy = BytesIO()
    panel_edits.export(book, copy)
    with ZipFile(copy) as out:
        root = etree.fromstring(out.read('海港/story.acbf'))
        assert root.findtext('.//{*}p') == 'Morning!' and root.xpath('//comment()')[0].text.strip() == 'publisher note'
        assert len(root.findall('.//{*}frame')) == len(state['frames'])
        assert 'reading.acbf' not in out.namelist()
    assert (book / 'original.cbz').read_bytes() == buf.getvalue()
