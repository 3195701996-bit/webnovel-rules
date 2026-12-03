"""Self-authored field notes for the Readest exchange test; reproducible ZIP entries."""
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


def make(path):
    ns = 'http://www.w3.org/1999/xhtml'
    files = {
        'mimetype': 'application/epub+zip',
        'META-INF/container.xml': '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles><rootfile full-path="EPUB/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        'EPUB/book.opf': '''<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">urn:survey:155:estuary</dc:identifier><dc:title>Estuary exchange</dc:title><dc:creator>Survey crew</dc:creator><dc:language>en</dc:language><meta property="dcterms:modified">2025-01-01T00:00:00Z</meta></metadata>
<manifest><item id="toc" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="a" href="west.xhtml" media-type="application/xhtml+xml"/><item id="b" href="east.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>''',
        'EPUB/nav.xhtml': f'<html xmlns="{ns}" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Contents</title></head><body><nav epub:type="toc"><ol><li><a href="west.xhtml">West quay</a></li><li><a href="east.xhtml">East quay</a></li></ol></nav></body></html>',
    }
    for side, lines in [
        ('West', ['At dawn 𠮷 placed the <em>brass gauge</em> beside the pier.',
                  'Two surveyors signed the field sheet before departure.',
                  'Sound the bell twice.', 'Keep watch.', 'Sound the bell twice.']),
        ('East', ['After lunch the tide reached the <strong>blue line</strong> on the piling.',
                  'The relief crew repeated the sounding before dusk.']),
    ]:
        sep = '\n' if side == 'West' else ''
        files[f'EPUB/{side.lower()}.xhtml'] = f'<html xmlns="{ns}"><head><title>{side} quay</title></head><body><h1>{side} quay</h1>' + sep.join(f'<p>{line}</p>' for line in lines) + '</body></html>'
    with ZipFile(path, 'w', ZIP_STORED) as archive:
        for name, content in files.items():
            archive.writestr(ZipInfo(name), content.encode())


if __name__ == '__main__':
    import sys
    make(Path(sys.argv[1]))
