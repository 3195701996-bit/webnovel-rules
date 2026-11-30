import json
from hashlib import sha256
from io import BytesIO

import pytest
from test_cbz_import import archive, png

from engine.epub_import import imported_content_topics
from engine.local_books import import_local_novel
from engine.manga.local_cbz import prepare_archive


def edition(subjects, *, version='3.0'):
    opf = f'''<package xmlns="http://www.idpf.org/2007/opf" version="{version}"
            xmlns:d="http://purl.org/dc/elements/1.1/" xmlns:f="urn:catalog-extension">
        <metadata><d:title>港口注册工程师交班记录</d:title><d:creator>值班主管</d:creator>
          <d:publisher>专业资料出版社</d:publisher>{subjects}</metadata>
        <manifest><item id="shift" href="shift.xhtml" media-type="application/xhtml+xml"/></manifest>
        <spine><itemref idref="shift"/></spine></package>'''
    return archive([
        ('META-INF/container.xml', '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>'),
        ('book.opf', opf),
        ('shift.xhtml', '<html><body><h1>安全培训</h1><p>值班主管核对了泵站记录。</p></body></html>'),
    ])


def import_edition(books, raw, filename='轮班审计.epub'):
    key = import_local_novel(books, filename, BytesIO(raw))['key']
    folder = books / key
    state = json.loads((folder / '_state.json').read_text())
    return folder, state['book'], state['local_import']


def publisher(topic):
    return {'origin': 'publisher', 'topic': topic}


@pytest.mark.parametrize('version', ['2.0', '3.0'])
def test_original_package_subjects_are_additive_and_edition_specific(tmp_path, version):
    declarations = '''
        <d:subject id="cert">   港口   调度 </d:subject><d:subject>港口 调度</d:subject>
        <d:subject>Business / Management</d:subject>
        <meta refines="#cert" property="term">QC-17</meta>
        <f:subject>其他目录标签</f:subject><subject>无命名空间前缀</subject>
        <f:record><d:subject>嵌套记录</d:subject></f:record>
        <meta property="d:subject">其他属性</meta>'''
    raw = edition(declarations, version=version)
    folder, book, imported = import_edition(tmp_path, raw)
    expected = [publisher('港口 调度'), publisher('Business / Management')]
    assert folder.name == 'local_' + sha256(raw).hexdigest()
    assert book['source_uid'] == 'local'
    assert book['content_topics'] == expected
    assert book['tags'] == ['港口 调度', 'Business / Management', '其他目录标签', '无命名空间前缀']
    second, other_book, other_import = import_edition(tmp_path, edition('', version=version))
    assert second != folder and other_book['name'] == book['name']
    assert imported_content_topics(second, other_book, other_import) == []
    (folder / 'original.epub').unlink()
    assert imported_content_topics(folder, book, imported) == expected
    assert imported_content_topics(second, book, imported) == []


def test_epub2_legacy_dc_metadata_wrapper(tmp_path):
    raw = edition('<dc-metadata><d:subject>专业档案</d:subject></dc-metadata>', version='2.0')
    _, book, _ = import_edition(tmp_path, raw)
    assert book['content_topics'] == [publisher('专业档案')]


def test_pre_upgrade_import_verifies_original_without_chapter_reads_or_cache_writes(tmp_path, monkeypatch):
    from engine import epub_import

    raw = edition('<d:subject>核验流程</d:subject>')
    folder, book, imported = import_edition(tmp_path, raw)
    del book['content_topics']
    book['tags'] = ['个人显示标签']
    state_file = folder / '_state.json'
    state = json.loads(state_file.read_text())
    state['book'] = book
    state_file.write_text(json.dumps(state))
    before = state_file.read_bytes()
    monkeypatch.setattr(epub_import, '_read_spine', lambda *args: pytest.fail('legacy lookup read the spine'))
    assert imported_content_topics(folder, book, imported) == [publisher('核验流程')]
    assert import_local_novel(tmp_path, 'reimport.epub', BytesIO(raw)) == {'key': folder.name, 'created': False}
    assert state_file.read_bytes() == before

    original = folder / 'original.epub'
    original.write_bytes(edition('<d:subject>其他班次</d:subject>'))
    assert imported_content_topics(folder, book, imported) == []
    original.unlink()
    assert imported_content_topics(folder, book, imported) == []
    peer = tmp_path / 'equivalent.epub'
    peer.write_bytes(raw)
    original.symlink_to(peer)
    assert imported_content_topics(folder, book, imported) == []
    assert imported_content_topics(folder, book, {}) == []


def test_plain_text_and_cbz_keep_local_classifications_separate(tmp_path):
    folder, book, imported = import_edition(tmp_path, '第一章 调度\n主管签发轮班表。'.encode(), '重型设备.txt')
    assert imported_content_topics(folder, book, imported) == []

    xml = '''<ComicInfo><Title>港口注册工程师交班记录</Title><Writer>码头项目经理</Writer>
        <Publisher>专业资料出版社</Publisher><Genre>职场, 工程管理</Genre>
        <Tags>轮班记录, 职场</Tags><Summary>合同审查</Summary></ComicInfo>'''
    raw = archive([('ComicInfo.xml', xml), ('page.png', png('gray'))])
    with prepare_archive(tmp_path, '轮班记录.cbz', BytesIO(raw)) as (stage, target, info):
        assert info['tags'] == ['职场', '工程管理', '轮班记录']
        assert info['content_topics'] == [{'origin': 'source', 'topic': tag} for tag in info['tags']]
        assert json.loads((stage / '_info.json').read_text())['content_topics'] == info['content_topics']
        assert target.name == info['comic_id'] == sha256(raw).hexdigest()



def test_cbz_foreign_extension_is_not_a_comicinfo_genre(tmp_path):
    xml = ('<ComicInfo xmlns:other="urn:archive-extension"><Title>码头工程师日志</Title>'
           '<other:Genre>旧目录标签</other:Genre><Genre>工程管理</Genre></ComicInfo>')
    raw = archive([('ComicInfo.xml', xml), ('page.png', png('gray'))])
    with prepare_archive(tmp_path, '资料.cbz', BytesIO(raw)) as (_, _, info):
        assert info['tags'] == ['旧目录标签']
        assert info['content_topics'] == [{'origin': 'source', 'topic': '工程管理'}]
