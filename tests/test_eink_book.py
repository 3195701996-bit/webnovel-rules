"""Offline #073 writer tests using self-drawn gauge calibration sheets."""

import asyncio
import os
import posixpath
import shutil
import subprocess
from io import BytesIO
from uuid import UUID
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest
from PIL import Image, ImageDraw

from engine.manga import eink_book, local_cbz
from engine.manga.comicinfo_export import (
    write_comicinfo_cbz,
    write_imported_comicinfo_cbz,
)


def gauge(index, fmt):
    image = Image.new("RGB", (32 + index, 58), "white")
    draw = ImageDraw.Draw(image)
    draw.line((2, 3, 2, 52), fill="black", width=2)
    for y in range(5, 52, 4):
        draw.line((2, y, 9 + index, y), fill="black")
    draw.line((4, 48, 21 + index, 9), fill="navy", width=2)
    out = BytesIO()
    image.save(out, fmt)
    return out.getvalue()


NAMES = [
    "第1话/2.GIF",
    "第1话/2.PNG",
    "第1话/3/inset.jpg",
    "第1话/10.jpg",
    "第10卷/1.webp",
]
XML = """<ComicInfo>
<Title>Gauge &amp; &lt;datum&gt;</Title><Writer>测绘组</Writer><PageCount>5</PageCount>
<LanguageISO>zh-Hans</LanguageISO><Manga>YesAndRightToLeft</Manga>
<Pages><Page Image="4" Bookmark="末页" DoublePage="true"/>
<Page Image="2" Type="FrontCover" Bookmark="潮位 &amp; &lt;基准&gt;" Key="datum" ImageSize="18" ImageWidth="8" ImageHeight="9"/>
</Pages><Review>Field edition</Review></ComicInfo>"""


def edition(xml=XML, metadata_slot=2):
    originals = [
        gauge(i, fmt) for i, fmt in enumerate(("GIF", "PNG", "JPEG", "JPEG", "WEBP"))
    ]
    entries = [(NAMES[i], originals[i]) for i in (4, 3, 1, 0, 2)]
    entries.extend(
        [("第1话/", b""), ("__MACOSX/thumb.png", b"ignored"), ("units.txt", b"metres")]
    )
    if xml is not None:
        entries.insert(metadata_slot, ("ComicInfo.xml", xml))
    source = BytesIO()
    with ZipFile(source, "w", ZIP_DEFLATED) as cbz:
        for name, data in entries:
            cbz.writestr(name, data)
    source.seek(11)
    # Reader order: whole volume, all parent leaves, then the nested chapter.
    return source, [originals[i] for i in (4, 0, 1, 3, 2)]


def render(data, width, height, palette):
    assert (width, height, palette) == (48, 72, "gray4")
    with Image.open(BytesIO(data)) as image:
        result = image.convert("L").resize((width, height))
    out = BytesIO()
    result.save(out, "PNG")
    return out.getvalue()


def export(target, source, fmt, callback=render, **kwargs):
    options = {"width": 48, "height": 72, "palette": "gray4"}
    options.update(kwargs)
    return eink_book.write_eink_book(
        target, source, **options, output_format=fmt, render_page=callback
    )


def members(archive):
    return [n for n in archive.namelist() if n.lower().endswith(".png")]


@pytest.mark.parametrize("slot", [0, 2, 8])
def test_cbz_remaps_global_marks_to_volume_and_nested_chapter_order(tmp_path, slot):
    source, originals = edition(metadata_slot=slot)
    before = source.getvalue()
    output = tmp_path / "gauge.cbz"
    seen = []

    def measure(data, *args):
        seen.append(data)
        return render(data, *args)

    assert export(output, source, "cbz", measure) is None
    assert seen == originals
    assert source.getvalue() == before and source.tell() == 11
    with ZipFile(output) as cbz:
        assert cbz.testzip() is None
        names = members(cbz)
        assert names == sorted(names) and len(set(names)) == len(originals)
        assert set(cbz.namelist()) == {*names, "ComicInfo.xml"}
        info = ET.fromstring(cbz.read("ComicInfo.xml"))
        assert (
            info.findtext("PageCount") == "5"
            and info.findtext("Manga") == "YesAndRightToLeft"
        )
        assert info.findtext("Review") == "Field edition"
        pages = info.findall("Pages/Page")
        assert [m.get("Bookmark") for m in pages] == [
            "末页",
            "第1话",
            None,
            None,
            "潮位 & <基准>",
        ]
        assert pages[4].get("Type") == "FrontCover" and pages[4].get("Key") == "datum"
        assert pages[0].get("DoublePage") == "true"
        for i, (name, mark) in enumerate(zip(names, pages, strict=True)):
            png = cbz.read(name)
            assert png == render(originals[i], 48, 72, "gray4")
            with Image.open(BytesIO(png)) as image:
                assert image.format == "PNG"
                assert (
                    image.size
                    == (int(mark.get("ImageWidth")), int(mark.get("ImageHeight")))
                    == (48, 72)
                )
            assert mark.get("Image") == str(i) and int(mark.get("ImageSize")) == len(
                png
            )


def read_epub(archive):
    """Follow the container, manifest and spine using only ZIP and the XML standard library."""
    container = ET.fromstring(archive.read("META-INF/container.xml"))
    opf_path = container.find(".//{*}rootfile").attrib["full-path"]
    package = ET.fromstring(archive.read(opf_path))
    items = {node.attrib["id"]: node for node in package.findall("{*}manifest/{*}item")}
    base = posixpath.dirname(opf_path)

    def path(item):
        return posixpath.normpath(posixpath.join(base, item.attrib["href"]))

    spine = package.find("{*}spine")
    leaves = [path(items[node.attrib["idref"]]) for node in spine.findall("{*}itemref")]
    nav_path = path(
        next(item for item in items.values() if item.get("properties") == "nav")
    )
    nav = ET.fromstring(archive.read(nav_path))
    nav_lists = {
        node.attrib["{http://www.idpf.org/2007/ops}type"]: [
            (
                a.text,
                posixpath.normpath(
                    posixpath.join(posixpath.dirname(nav_path), a.attrib["href"])
                ),
            )
            for a in node.findall(".//{*}a")
        ]
        for node in nav.findall(".//{*}nav")
    }
    covers = [
        path(item) for item in items.values() if item.get("properties") == "cover-image"
    ]
    return package, spine, leaves, nav_lists, covers


@pytest.mark.parametrize("marked", [True, False])
def test_fixed_layout_epub_graph_and_pixels(marked):
    source, originals = edition(
        XML if marked else "<ComicInfo><Series>Gauge atlas</Series></ComicInfo>"
    )
    out = BytesIO()
    export(out, source, "epub")
    assert out.tell() == 0
    with ZipFile(out) as epub:
        assert epub.testzip() is None
        first = epub.infolist()[0]
        assert (first.filename, first.compress_type, first.extra) == (
            "mimetype",
            ZIP_STORED,
            b"",
        )
        assert epub.read(first) == b"application/epub+zip"
        package, spine, leaves, nav, covers = read_epub(epub)
        meta = package.find("{*}metadata")
        assert meta.findtext("{*}title") == (
            "Gauge & <datum>" if marked else "Gauge atlas"
        )
        assert meta.findtext("{*}language") == ("zh-Hans" if marked else "und")
        assert meta.findtext("{*}meta[@property='rendition:layout']") == "pre-paginated"
        assert spine.get("page-progression-direction") == ("rtl" if marked else "ltr")
        assert nav["page-list"] == [(str(i), leaf) for i, leaf in enumerate(leaves, 1)]
        assert nav["toc"] == (
            [("末页", leaves[0]), ("第1话", leaves[1]), ("潮位 & <基准>", leaves[4])]
            if marked
            else [("第10卷", leaves[0]), ("第1话", leaves[1]), ("第1话/3", leaves[4])]
        )
        for i, (leaf, original) in enumerate(zip(leaves, originals, strict=True)):
            page = ET.fromstring(epub.read(leaf))
            assert page.tag == "{http://www.w3.org/1999/xhtml}html"
            assert (
                page.find("{*}head/{*}meta[@name='viewport']").get("content")
                == "width=48, height=72"
            )
            img = page.find(".//{*}img")
            path = posixpath.normpath(
                posixpath.join(posixpath.dirname(leaf), img.attrib["src"])
            )
            assert epub.read(path) == render(original, 48, 72, "gray4")
            if i == (4 if marked else 0):
                assert covers == [path]


@pytest.mark.parametrize("kind", ["download", "import"])
def test_existing_writer_output_can_be_converted(tmp_path, kind):
    edition_stream = BytesIO()
    if kind == "download":
        book = tmp_path / "surveys" / "bay"
        chapter = book / "gauges"
        chapter.mkdir(parents=True)
        originals = [gauge(1, "PNG"), gauge(2, "JPEG")]
        for i, data in enumerate(originals):
            (chapter / f"{i}.jpg").write_bytes(data)
        write_comicinfo_cbz(
            edition_stream,
            metadata={"title": "Field atlas"},
            book_dirs=[book],
            chapters=[{"id": "gauges", "name": "Gauges"}],
            resolve_chapter_dirs=lambda _: [chapter],
        )
    else:
        source, originals = edition(metadata_slot=0)
        path = tmp_path / "source.cbz"
        path.write_bytes(source.getvalue())
        with path.open("rb") as original:
            write_imported_comicinfo_cbz(edition_stream, original=original, info={})
        assert path.read_bytes() == source.getvalue()
    before = edition_stream.getvalue()
    output = BytesIO()
    export(output, edition_stream, "cbz")
    with ZipFile(output) as cbz:
        assert [cbz.read(n) for n in members(cbz)] == [
            render(d, 48, 72, "gray4") for d in originals
        ]
    assert edition_stream.getvalue() == before


def test_streams_one_page_through_renderer_before_reading_next(monkeypatch):
    source, originals = edition()
    target = BytesIO()
    events = []
    original_read, original_write = ZipFile.read, ZipFile.writestr

    def read(archive, name, *args):
        member = getattr(name, "filename", name)
        if member in NAMES:
            events.append("read")
        return original_read(archive, name, *args)

    def write(archive, name, *args):
        if str(name).endswith(".png"):
            events.append("write")
        return original_write(archive, name, *args)

    def callback(data, *args):
        events.append("render")
        return render(data, *args)

    monkeypatch.setattr(ZipFile, "read", read)
    monkeypatch.setattr(ZipFile, "writestr", write)
    export(target, source, "epub", callback)
    assert events == ["read", "render", "write"] * len(originals)


@pytest.mark.parametrize("fmt", ["epub", "cbz"])
def test_render_error_rolls_back_after_first_page(fmt):
    source, originals = edition()
    before = source.getvalue()
    out = BytesIO()

    def broken(data, *args):
        if data == originals[1]:
            raise RuntimeError("gauge calibration failed")
        return render(data, *args)

    with pytest.raises(RuntimeError, match="calibration"):
        export(out, source, fmt, broken)
    assert out.getvalue() == b"" and out.tell() == 0
    assert source.getvalue() == before and source.tell() == 11


@pytest.mark.parametrize(
    "xml",
    [
        None,
        "<ComicInfo><Pages><Page Image='9'/></Pages></ComicInfo>",
        "<ComicInfo><Pages><Page Image='1'/><Page Image='1'/></Pages></ComicInfo>",
    ],
)
def test_rejects_ambiguous_page_metadata(xml):
    source, _ = edition(xml)
    out = BytesIO()
    with pytest.raises(ValueError):
        export(
            out,
            source,
            "cbz",
            lambda *_: pytest.fail("invalid metadata reached renderer"),
        )
    assert out.getvalue() == b""


@pytest.mark.parametrize(
    "case", ["format", "dimensions", "input-page", "output-page", "archive", "png"]
)
def test_limits_and_invalid_render_output(monkeypatch, case):
    source, originals = edition()
    out = BytesIO()
    options = {"width": 32_000_001} if case == "dimensions" else {}
    callback = lambda *_: pytest.fail("invalid input reached renderer")
    if case == "input-page":
        monkeypatch.setattr(eink_book, "MAX_PAGE", max(map(len, originals)) - 1)
    if case == "output-page":
        limit = max(map(len, originals))
        monkeypatch.setattr(eink_book, "MAX_PAGE", limit)
        callback = lambda *_: bytes(limit + 1)
    if case == "archive":
        monkeypatch.setattr(local_cbz, "MAX_ARCHIVE", len(source.getvalue()) - 1)
    if case == "png":
        callback = lambda *_: gauge(1, "JPEG")
    with pytest.raises(ValueError):
        export(out, source, "pdf" if case == "format" else "cbz", callback, **options)
    assert out.getvalue() == b""


def test_nonempty_target_and_source_alias_preserve_bytes(tmp_path):
    source, _ = edition()
    before = source.getvalue()
    existing = tmp_path / "original.cbz"
    existing.write_bytes(before)
    with existing.open("rb") as original, pytest.raises(ValueError):
        export(existing, original, "epub")
    with pytest.raises(ValueError):
        export(source, source, "cbz")
    assert source.getvalue() == before == existing.read_bytes()


def test_forward_only_sink_receives_complete_book():
    class Sink(BytesIO):
        def write(self, chunk):
            return super().write(chunk[:127])

        def seekable(self):
            return False

        def seek(self, *args):
            raise AssertionError("attempted seek on output sink")

    sink = Sink()
    source, _ = edition()
    export(sink, source, "epub")
    with ZipFile(BytesIO(sink.getvalue())) as archive:
        assert archive.testzip() is None


@pytest.mark.parametrize("fmt", ["epub", "cbz"])
def test_external_interoperability(tmp_path, fmt):
    source, originals = edition()
    dest = tmp_path / f"calibration.{fmt}"
    export(dest, source, fmt)
    if fmt == "cbz":
        xsd = os.environ.get("COMICINFO_V2_XSD")
        if not xsd:
            pytest.skip("set COMICINFO_V2_XSD to the published ComicInfo 2.0 schema")
        from lxml import etree

        ComicArchive = pytest.importorskip("comicapi.comicarchive").ComicArchive

        with ZipFile(dest) as cbz:
            etree.XMLSchema(etree.parse(xsd)).assertValid(
                etree.fromstring(cbz.read("ComicInfo.xml"))
            )
        reader = ComicArchive(dest)
        md = reader.read_cix()
        assert md.page_count == reader.get_number_of_pages() == len(originals)
        assert (
            md.manga == "YesAndRightToLeft"
            and md.pages[4]["Bookmark"] == "潮位 & <基准>"
        )
        assert [reader.get_page(i) for i in range(md.page_count)] == [
            render(d, 48, 72, "gray4") for d in originals
        ]
    else:
        jar = os.environ.get("EPUBCHECK_JAR")
        if jar:
            command = [os.environ.get("JAVA", "java"), "-jar", jar]
        elif executable := shutil.which("epubcheck"):
            command = [executable]
        else:
            pytest.skip("install epubcheck or set EPUBCHECK_JAR")
        run = subprocess.run(
            [*command, str(dest), "--failonwarnings"],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.parametrize("fmt", ["cbz", "epub"])
def test_downloaded_padded_order_survives_across_aliases(tmp_path, fmt):
    book = tmp_path / "local" / "gauges"
    alias = tmp_path / "alias" / "gauges"
    order = [("survey", "第1话"), ("volume", "卷")]
    originals = [gauge(i, "PNG") for i in range(4)]
    for i, (key, _) in enumerate(order):
        for n, base in enumerate((alias, book)):
            folder = base / key
            folder.mkdir(parents=True)
            (folder / f"{n}.jpg").write_bytes(originals[2 * i + n])
    source = BytesIO()
    write_comicinfo_cbz(
        source,
        metadata={"title": "Gauge atlas"},
        book_dirs=[book, alias],
        chapters=[{"id": key, "name": label} for key, label in order],
        resolve_chapter_dirs=lambda key: [book / key, alias / key],
    )
    output = tmp_path / f"split-alias.{fmt}"
    export(output, source, fmt)
    with ZipFile(output) as archive:
        assert [archive.read(n) for n in members(archive)] == [
            render(d, 48, 72, "gray4") for d in originals
        ]
        if fmt == "cbz":
            pages = ET.fromstring(archive.read("ComicInfo.xml")).findall("Pages/Page")
            assert [p.get("Bookmark") for p in pages] == ["第1话", None, "卷", None]
        else:
            _, _, leaves, nav, _ = read_epub(archive)
            assert nav["toc"] == [("第1话", leaves[0]), ("卷", leaves[2])]


@pytest.mark.parametrize("fmt", ["cbz", "epub"])
def test_root_pages_have_no_synthetic_chapter_and_use_actual_png_size(fmt):
    source, target = BytesIO(), BytesIO()
    with ZipFile(source, "w") as archive:
        archive.writestr("./1.png", gauge(0, "PNG"))
        archive.writestr("2.png", gauge(1, "PNG"))
        archive.writestr(
            "ComicInfo.xml",
            "<ComicInfo><Title>Gauge</Title><Review>Checked</Review></ComicInfo>",
        )
    export(target, source, fmt, lambda data, *_: data)
    with ZipFile(target) as result:
        if fmt == "cbz":
            root = ET.fromstring(result.read("ComicInfo.xml"))
            assert [n.tag for n in root] == ["Title", "PageCount", "Pages", "Review"]
            assert [
                (m.get("Bookmark"), m.get("ImageWidth"), m.get("ImageHeight"))
                for m in root.findall("Pages/Page")
            ] == [(None, "32", "58"), (None, "33", "58")]
        else:
            _, _, leaves, nav, _ = read_epub(result)
            assert nav["toc"] == [("Gauge", leaves[0])]
            assert [
                ET.fromstring(result.read(leaf)).find("{*}head/{*}meta").get("content")
                for leaf in leaves
            ] == ["width=32, height=58", "width=33, height=58"]


@pytest.mark.parametrize("fmt", ["epub", "cbz"])
@pytest.mark.parametrize("destination", ["stream", "new-path", "empty-path", "forward"])
def test_cancellation_rolls_back_a_large_edition(tmp_path, fmt, destination):
    png = gauge(0, "PNG")
    source = tmp_path / "large.cbz"
    with ZipFile(source, "w") as archive:
        for i in range(1024):
            archive.writestr(f"gauges/{i + 1}.png", png)
        archive.writestr(
            "ComicInfo.xml", "<ComicInfo><Title>Tide charts</Title></ComicInfo>"
        )
    before = source.read_bytes()
    target = tmp_path / f"cancelled.{fmt}"
    if destination == "empty-path":
        target.touch()
    elif destination == "stream":
        target = BytesIO()
    elif destination == "forward":

        class Forward(BytesIO):
            def seekable(self):
                return False

        target = Forward()
    calls = 0

    def cancel(data, *args):
        nonlocal calls
        calls += 1
        if calls == 513:
            raise asyncio.CancelledError("export stopped")
        return data

    with source.open("rb") as original:
        original.seek(27)
        with pytest.raises(asyncio.CancelledError, match="export stopped"):
            export(target, original, fmt, cancel)
        assert original.tell() == 27 and calls == 513
    assert source.read_bytes() == before
    if destination in ("stream", "forward"):
        assert target.getvalue() == b"" and target.tell() == 0
    elif destination == "empty-path":
        assert target.read_bytes() == b""
    else:
        assert not target.exists()


@pytest.mark.parametrize("fmt", ["epub", "cbz"])
def test_total_rendered_size_guard_rolls_back_even_with_small_source(monkeypatch, fmt):
    source, _ = edition()
    target = BytesIO()
    limit = 20_000
    monkeypatch.setattr(local_cbz, "MAX_ARCHIVE", limit)
    png = BytesIO()
    Image.new("RGB", (64, 64), "white").save(png, "PNG", compress_level=0)
    calls = 0

    def render_large(*args):
        nonlocal calls
        calls += 1
        return png.getvalue()

    with pytest.raises(ValueError, match="容量"):
        export(target, source, fmt, render_large)
    assert calls == 2 and target.getvalue() == b""


def test_epub_uuid_survives_repacking_and_display_choices_and_distinguishes_scope():
    def source(title, when, data, *, count=2):
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            for i in reversed(range(count)):
                member = ZipInfo(f"gauges/{i}.png", date_time=(when, 1, 1, 0, 0, 0))
                archive.writestr(
                    member,
                    data,
                    compress_type=ZIP_STORED if when == 2000 else ZIP_DEFLATED,
                )
            archive.writestr(
                "ComicInfo.xml", f"<ComicInfo><Title>{title}</Title></ComicInfo>"
            )
        return stream

    def uid(book, key=None, width=48, palette="gray4"):
        target = BytesIO()

        def scale(data, width, height, palette):
            with Image.open(BytesIO(data)) as image:
                scaled = image.convert("RGB" if palette == "color" else "L").resize(
                    (width, height)
                )
            out = BytesIO()
            scaled.save(out, "PNG")
            return out.getvalue()

        export(target, book, "epub", scale, book_key=key, width=width, palette=palette)
        with ZipFile(target) as epub:
            package = read_epub(epub)[0]
        identifier = package.find("{*}metadata/{*}identifier")
        assert identifier.get("id") == package.get("unique-identifier")
        uid = UUID(identifier.text)
        assert uid.version == 5
        return uid

    data = gauge(0, "PNG")
    original = source("Gauge A", 2000, data)
    repacked = source("Gauge A", 2025, data)
    updated = source("Gauge A corrected", 2025, gauge(1, "PNG"))
    whole = '["atlas","gauge-a",null]'
    assert uid(original, whole) == uid(updated, whole, width=36, palette="color")
    assert (
        len(
            {
                uid(original, whole),
                uid(original, '["atlas","gauge-a","section-1"]'),
                uid(original, '["atlas","gauge-b",null]'),
            }
        )
        == 3
    )
    fallback = uid(original)
    assert fallback == uid(repacked, width=36, palette="color")
    assert (
        len(
            {
                fallback,
                uid(source("Gauge B", 2000, data)),
                uid(source("Gauge A", 2000, gauge(2, "PNG"))),
                uid(source("Gauge A", 2000, data, count=1)),
            }
        )
        == 4
    )


def test_short_write_failure_during_final_delivery_is_reported():
    class Disconnect:
        def __init__(self):
            self.prefix = bytearray()

        def write(self, data):
            if self.prefix:
                raise BrokenPipeError("disconnected")
            self.prefix.extend(data[:16])
            return 16

    source, _ = edition()
    sink = Disconnect()
    with pytest.raises(BrokenPipeError, match="disconnected"):
        export(sink, source, "epub")
    assert len(sink.prefix) == 16 and source.tell() == 11


def test_seekable_target_write_failure_allows_retry():
    class DiskFull(BytesIO):
        failing = True

        def write(self, data):
            if self.failing and self.tell() > 700:
                raise OSError("disk full")
            return super().write(data)

    target = DiskFull()
    source, _ = edition()
    with pytest.raises(OSError, match="disk full"):
        export(target, source, "cbz")
    assert target.getvalue() == b"" and target.tell() == 0
    target.failing = False
    export(target, source, "cbz")
    with ZipFile(target) as archive:
        assert archive.testzip() is None
