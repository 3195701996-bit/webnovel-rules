from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from zipfile import ZipFile

from PIL import Image, ImageOps


def test_physical_exif_seam_conflicts_and_portable_reimport(isolated_comic_library):
    client, _ = isolated_comic_library
    data = BytesIO()
    scan = Image.new('RGB', (45, 81))
    scan.putdata([(x * 4, y * 3, x + y) for y in range(81) for x in range(45)])
    exif = Image.Exif()
    exif[274] = 6
    scan.save(data, 'JPEG', exif=exif)
    wide = ImageOps.exif_transpose(Image.open(BytesIO(data.getvalue())))
    raw = BytesIO()
    with ZipFile(raw, 'w') as z:
        z.writestr('A/1.jpg', data.getvalue())
        z.writestr('A/2.jpg', data.getvalue())
        z.writestr('B/1.jpg', data.getvalue())
        z.writestr('ComicInfo.xml', '<ComicInfo><PageCount>3</PageCount><Pages>'
                   '<Page Image="0" Bookmark="Original"/><Page Image="2" Bookmark="Appendix"/></Pages></ComicInfo>')

    def book(blob):
        imported = client.post('/api/manga/import?filename=field.cbz', data=blob)
        assert imported.status_code == 201
        base = '/api/manga/local_cbz/' + imported.json['key']
        return base, [base + '/chapter/' + chapter['id'] for chapter in client.get(base).json['chapters']]

    base, (a, b) = book(raw.getvalue())
    url = a + '/scan-half/1'
    view = client.get(url).json
    assert (view['width'], view['height'], view['eligible']) == (81, 45, True)
    def edit(seam):
        return client.post(url, json=dict(action='split', first='right', seam=seam))
    for invalid in (0, 81, -1, 2.5, True):
        assert edit(invalid).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: edit(37).status_code, range(2))) == [200, 409]
    assert client.post(a + '/half-spreads', json=dict(first=1, side='left')).status_code == 409
    plan = client.get(url).json['plan']
    assert client.post(url, json=dict(action='mark', side='right', previous=plan)).json['marks'] == [dict(page=1, side='right')]
    assert client.get(b + '/scan-half/1').json['marks'] == []
    assert client.post(url, json=dict(action='remove', previous=plan)).status_code == 409
    derived = client.get(base + '/scan-halves.cbz')
    assert derived.status_code == 200
    copy, (new_a, _) = book(derived.data)
    pages = client.get(new_a + '/urls').json
    assert pages['count'] == 3
    for item, box in zip(pages['images'], [(37, 0, 81, 45), (0, 0, 37, 45)]):
        im = Image.open(BytesIO(client.get(item['url']).data))
        assert im.size == wide.crop(box).size and im.tobytes() == wide.crop(box).tobytes()
    assert client.get(pages['images'][2]['url']).data == data.getvalue()
    assert sorted((m['name'], m['page']) for m in client.get(copy + '/bookmarks').json['embedded']) == [('Appendix', 1), ('Original', 1)]
    plan = client.get(url).json['plan']
    assert client.post(url, json=dict(action='remove', previous=plan)).json['marks'] == []
    assert client.get(base + '/original').data == raw.getvalue()
