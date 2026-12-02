import hashlib
from io import BytesIO
from pathlib import Path
import shutil
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

FIXTURE = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/cbr063/harbor.cbr"
PAGES = [
    "ad18e47ae4d3802959f7c4e8cc3cb3df7fc7d578ca3c8078ac52acc50a242b0f",
    "eac49d1f875852b4fea60155053f38035a4fc5c53ebf960b881a7ec6c5fc58ff",
    "027ec8a22e58832d706dd3927e2f9d409f5be84aef7269fb6582b275d8eaddba",
]


def test_real_rar_pages_and_reimport_identity(isolated_comic_library):
    client, _ = isolated_comic_library
    raw = FIXTURE.read_bytes()
    assert raw.startswith(b"Rar!\x1a\x07\x01\x00")
    endpoint = "/api/manga/import?filename=harbor.CBR"
    first = client.post(endpoint, data=raw)
    assert first.status_code == 201, first.json
    api = "/api/manga/local_cbz/" + first.json["key"]
    derived = client.get(api + "/original")
    assert derived.headers["Content-Type"].startswith("application/vnd.comicbook+zip")
    with ZipFile(BytesIO(derived.data)) as archive:
        assert archive.testzip() is None
        assert [hashlib.sha256(archive.read(f"page{i}.png")).hexdigest() for i in (1, 2, 10)] == PAGES
    again = client.post(endpoint, data=raw)
    assert again.json["key"] == first.json["key"] and again.json["created"] is False
    chapter, = client.get(api + "?catalog=local").json["chapters"]
    for index, digest in enumerate(PAGES):
        photo = client.get(f"{api}/chapter/{chapter['id']}/img/{index}?catalog=local")
        assert hashlib.sha256(photo.data).hexdigest() == digest


def test_missing_decoder_only_disables_cbr(isolated_comic_library, monkeypatch):
    from engine.manga import cbr
    from test_cbz_import import archive, png
    client, _ = isolated_comic_library
    cbr._decoder.cache_clear()
    monkeypatch.setattr(cbr, "find_library", lambda name: None)
    bad = client.post("/api/manga/import?filename=test.cbr", data=FIXTURE.read_bytes())
    assert bad.status_code == 400 and "libarchive" in bad.json["error"]
    assert client.post("/api/manga/import?filename=test.cbz", data=archive([("1.png", png("green"))])).status_code == 201


@pytest.mark.parametrize(("sample", "error"), [
    ("first-volume.cbr", "分卷"),
    ("encrypted.cbr", "加密"),
    ("truncated", "不完整"),
    ("zip", "RAR 文件头"),
])
def test_rejects_unsupported_archives_without_registering(isolated_comic_library, sample, error):
    from test_cbz_import import archive, png
    client, root = isolated_comic_library
    if sample == "truncated":
        # Inside the ComicInfo header after all three valid page records.
        data = FIXTURE.read_bytes()[:-88]
    elif sample == "zip":
        data = archive([("1.png", png("blue"))])
    else:
        data = (Path(__file__).parent / "fixtures/cbr063" / sample).read_bytes()
    response = client.post("/api/manga/import?filename=book.cbr", data=data)
    assert response.status_code == 400 and error in response.json["error"]
    assert not list((root / "downloads/local_cbz").glob("*/.registered"))


def test_chrome_file_picker_bad_then_real_rar_and_offline_resume(
        isolated_comic_library, reader_browser, tmp_path, monkeypatch):
    from server import state
    monkeypatch.setattr(state, "MANGA_LIBRARY_STATS_FILE", str(tmp_path / "stats.json"))
    monkeypatch.setattr(state, "_manga_lib_stats", {})
    monkeypatch.setattr(state, "_manga_stats_pending", set())
    monkeypatch.setattr(state, "_manga_lib_rev", 0)
    client, root = isolated_comic_library
    base, page = reader_browser  # Browser routing allows only the isolated loopback origin.
    page.add_init_script("localStorage.manga_reader_settings ??= JSON.stringify({mode:'paged',prefetchPages:0})")
    page.goto(base + "/library?tab=downloaded")

    def pick(path):
        with page.expect_file_chooser() as chooser:
            page.get_by_text("导入 TXT、EPUB 或 CBZ / CBR、PDF", exact=True).click()
        chooser.value.set_files(str(path))

    source = tmp_path / "海图.cbr"
    shutil.copyfile(FIXTURE, source)
    corrupt = tmp_path / "缺页.cbr"
    corrupt.write_bytes(source.read_bytes()[:150])
    original = corrupt.read_bytes()
    pick(corrupt)
    expect(page.locator("#local-book-import-status")).to_contain_text("导入失败")
    assert corrupt.read_bytes() == original
    assert not list((root / "downloads/local_cbz").glob("*/.registered"))
    pick(source)
    page.get_by_role("link", name="打开作品").click()
    page.get_by_text("从头开始", exact=True).click()
    expect(page).to_have_title("港湾色样 · 漫画阅读")

    def pixel(number, rgb):
        image = page.locator(f"#stage img[src*='/img/{number - 1}?']")
        expect(image).to_be_visible()
        actual = image.evaluate("""async img => {
            await img.decode(); const c=document.createElement('canvas'); c.width=c.height=1;
            const ctx=c.getContext('2d'); ctx.drawImage(img,165,145,1,1,0,0,1,1);
            return Array.from(ctx.getImageData(0,0,1,1).data).slice(0,3);
        }""")
        assert actual == rgb

    pixel(1, [180, 70, 53])
    assert source.read_bytes() == FIXTURE.read_bytes()
    source.unlink()  # Remove only the disposable picker copy; reopening must use the shelf.
    page.keyboard.press("ArrowRight")
    pixel(2, [18, 146, 108])
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 3")
    page.wait_for_function("""async () => {
        const r = await fetch('/api/manga/history');
        return (await r.json()).history.some(x => x.pos?.endsWith(' P2'));
    }""")
    # The isolated Flask fixture disables background workers. Run their real local file scan.
    state._manga_stats_verify_once()
    page.goto(base + "/library?tab=downloaded")
    page.locator(".manga-library-actions").get_by_role("button", name="继续阅读").click()
    pixel(2, [18, 146, 108])
    page.screenshot(path=tmp_path / "offline-page2.png")
    page.keyboard.press("ArrowRight")
    pixel(3, [115, 80, 170])
