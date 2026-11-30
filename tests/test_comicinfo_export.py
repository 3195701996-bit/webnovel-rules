"""#074, self-authored survey sheets. No network, upstream adapters or production books."""

import hashlib
import json
import os
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from lxml import etree
from PIL import Image

from engine.manga import local_cbz
from engine.manga.comicinfo_export import (
    write_comicinfo_cbz,
    write_imported_comicinfo_cbz,
)


def sheet(index, fmt="PNG"):
    stream = BytesIO()
    Image.new("RGB", (41 + index, 67), (27, 81, index)).save(stream, fmt)
    return stream.getvalue()


def xml_of(archive):
    return etree.fromstring(archive.read("ComicInfo.xml"))


@pytest.fixture
def survey(isolated_comic_library):
    from server import state

    _, root = isolated_comic_library
    source, cid = "copymanga", "harbor-atlas"
    book = root / "downloads" / source / cid
    alias = root / "cache/copymanga_web" / cid
    first = {
        "id": "z-chart",
        "name": "水准 / 复核",
        "group": "第十二卷",
        "download_page_count": 12,
        "double_pages": [10],
    }
    second = {
        "id": "a-chart",
        "name": "附图",
        "group": "第十二卷",
        "download_page_count": 1,
    }
    expected = [sheet(i) for i in range(13)]
    # Export order must follow the reader's catalog, irrespective of chapter ID,
    # disk order, filename width or which declared transport actually owns a page.
    for path in (
        book / first["id"],
        alias / first["id"],
        alias / second["id"],
        alias / "cache-only",
    ):
        path.mkdir(parents=True)
    for i in reversed(range(12)):
        base = alias if i % 2 else book
        # HTTP downloads often retain a .jpg extension around original PNG/WebP data.
        (base / first["id"] / f"{i}.jpg").write_bytes(expected[i])
    (alias / first["id"] / "00000.png").write_bytes(sheet(88))
    (alias / second["id"] / "0000.png").write_bytes(expected[-1])
    (alias / "cache-only/0000.png").write_bytes(sheet(45))
    (alias / "_info.json").write_text(json.dumps({"chapters": [first, second]}))
    (book / "cover.png").write_bytes(sheet(52))
    args = {
        "metadata": {
            "title": "港图 & <校订>",
            "series": "港区测绘志",
            "author": ["甲", "乙"],
            "description": "潮位与水准",
            "series_group": "海道档案",
            "page_direction": "rtl",
        },
        "chapters": [first, second],
        "book_dirs": [book, alias],
        "resolve_chapter_dirs": lambda chapter: state._manga_local_media_dirs(
            source, cid, chapter, downloaded_only=True
        ),
    }
    return args, expected, book, alias


def export(args):
    out = BytesIO()
    write_comicinfo_cbz(out, **args)
    assert out.tell() == 0
    return out


def test_downloads_sorted_by_reader_and_numeric_page_index(survey):
    args, expected, _, _ = survey
    out = export(args)
    with ZipFile(out) as cbz:
        names = [n for n in cbz.namelist() if n != "ComicInfo.xml"]
        assert names == sorted(names) and len(names) == 13
        assert all(n.endswith(".png") for n in names)
        assert [cbz.read(n) for n in names] == expected
        xml = xml_of(cbz)
        assert [n.tag for n in xml] == [
            "Title",
            "Series",
            "Volume",
            "Summary",
            "Writer",
            "PageCount",
            "Manga",
            "SeriesGroup",
            "Pages",
        ]
        assert [
            xml.findtext(k)
            for k in ("Title", "Series", "Volume", "Writer", "PageCount", "Manga")
        ] == ["港图 & <校订>", "港区测绘志", "12", "甲, 乙", "13", "YesAndRightToLeft"]
        pages = xml.findall("Pages/Page")
        assert [int(p.get("Image")) for p in pages] == list(range(13))
        assert [int(p.get("ImageSize")) for p in pages] == [len(v) for v in expected]
        assert [int(p.get("ImageWidth")) for p in pages] == list(range(41, 54))
        assert [p.get("Bookmark") for p in pages if p.get("Bookmark")] == [
            "第十二卷 · 水准 / 复核",
            "第十二卷 · 附图",
        ]
        assert [p.get("Image") for p in pages if p.get("DoublePage")] == ["10"]
    out.seek(0)  # ZIP inspection above consumed the stream.
    with local_cbz.prepare_archive(survey[2].parent / "reimport", "测图.cbz", out) as (
        stage,
        _,
        info,
    ):
        assert info["page_direction"] == "rtl" and info["author"] == "甲, 乙"
        assert info["chapters"][0]["double_pages"] == [10]
        pages = [
            p.read_bytes()
            for ch in info["chapters"]
            for p in sorted((stage / ch["id"]).glob("*.png"))
        ]
        assert pages == expected


def test_volume_and_group_are_not_guessed_from_ordinal_or_episode_number(survey):
    args, _, _, _ = survey
    first, second = args["chapters"]
    args.update(
        metadata={"title": "潮位日记", "page_direction": "rtl"},
        direction="ltr",
        chapters=[
            dict(first, name="第12话", group="航道组"),
            dict(second, name="第3卷", group=""),
        ],
    )
    with ZipFile(export(args)) as cbz:
        xml = xml_of(cbz)
        for tag in (
            "Number",
            "Volume",
            "SeriesGroup",
            "Series",
            "Manga",
            "Year",
            "Publisher",
            "Count",
        ):
            assert xml.find(tag) is None
        assert xml.find("Pages/Page").get("Bookmark") == "航道组 · 第12话"
    args.update(chapters=[dict(second, name="第九卷", group="")])
    with ZipFile(export(args)) as cbz:
        assert xml_of(cbz).findtext("Volume") == "9"
        assert xml_of(cbz).findtext("PageCount") == "1"


@pytest.mark.parametrize(
    "problem",
    [
        "hole",
        "short",
        "corrupt",
        "cache-only",
        "other-book",
        "page-link",
        "chapter-link",
        "duplicate-id",
        "same-directory",
    ],
)
def test_ineligible_or_changed_content_never_leaves_partial_artifact(survey, problem):
    args, _, book, alias = survey
    first, second = args["chapters"]
    second_page = alias / second["id"] / "0000.png"
    if problem == "hole":
        second_page.rename(second_page.with_name("0001.png"))
    elif problem == "short":
        second["download_page_count"] = 2
    elif problem == "corrupt":
        second_page.write_bytes(b"not a survey sheet")
    elif problem == "cache-only":
        args["chapters"] = [{"id": "cache-only", "name": "在线缓存"}]
    elif problem == "other-book":
        other = book.parent / "other" / second["id"]
        other.mkdir(parents=True)
        (other / "0000.png").write_bytes(sheet(43))
        args["resolve_chapter_dirs"] = lambda ch: [other]
    elif problem == "page-link":
        second_page.unlink()
        second_page.symlink_to(book / "cover.png")
    elif problem == "chapter-link":
        link = book / "link"
        link.symlink_to(alias / second["id"], target_is_directory=True)
        args["resolve_chapter_dirs"] = lambda ch: [link]
    elif problem == "duplicate-id":
        args["chapters"] = [first, first]
    else:
        args["resolve_chapter_dirs"] = lambda ch: [
            book / first["id"],
            alias / first["id"],
        ]
    out = BytesIO()
    with pytest.raises((ValueError, OSError)):
        write_comicinfo_cbz(out, **args)
    assert out.getvalue() == b""


def test_export_does_not_change_existing_image_zip(survey, isolated_comic_library):
    client, _ = isolated_comic_library
    args, _, book, _ = survey

    def legacy_files():
        response = client.get(f"/api/manga/copymanga/{book.name}/zip")
        try:
            assert (
                response.status_code == 200 and response.mimetype == "application/zip"
            )
            with ZipFile(BytesIO(response.get_data())) as archive:
                return {name: archive.read(name) for name in archive.namelist()}
        finally:
            response.close()

    before = legacy_files()
    assert "ComicInfo.xml" not in before and "z-chart/0.jpg" in before
    with ZipFile(export(args)) as edition:
        assert "ComicInfo.xml" in edition.namelist()
    assert legacy_files() == before


def test_page_replaced_while_exporting_aborts_fresh_stream(survey, monkeypatch):
    from engine.manga import comicinfo_export

    args, _, book, _ = survey
    read_page = comicinfo_export._read_page

    def replace_next_page(path, stamp):
        if path.name == "0.jpg":
            (book / "z-chart/2.jpg").write_bytes(sheet(66))
        return read_page(path, stamp)

    monkeypatch.setattr(comicinfo_export, "_read_page", replace_next_page)
    out = BytesIO()
    with pytest.raises(ValueError, match="已更改"):
        write_comicinfo_cbz(out, **args)
    assert out.getvalue() == b""


def test_existing_output_is_preserved(survey):
    stream = BytesIO(b"previous archive")
    with pytest.raises(ValueError):
        write_comicinfo_cbz(stream, **survey[0])
    assert stream.getvalue() == b"previous archive"


def original_at(path, xml):
    with ZipFile(path, "w") as cbz:
        cbz.comment = b"survey"
        cbz.writestr("02/10.png", sheet(10))
        cbz.writestr("01/1.png", sheet(1))
        cbz.writestr("02/2.png", sheet(2))
        cbz.writestr("survey-note.txt", b"observations")
        if xml is not None:
            cbz.writestr("metadata/ComicInfo.xml", xml)
    return path


@pytest.fixture
def open_original():
    from server.imported_file import open_original

    return open_original


def test_export_uses_the_descriptor_verified_against_the_import_id(
    tmp_path, open_original
):
    path = original_at(
        tmp_path / "original.cbz", "<ComicInfo><Title>港区底图</Title></ComicInfo>"
    )
    verified_bytes = path.read_bytes()
    cid = hashlib.sha256(verified_bytes).hexdigest()
    replacement = tmp_path / "replacement.cbz"
    with ZipFile(replacement, "w") as archive:
        archive.writestr("replacement.png", sheet(49))
        archive.writestr(
            "ComicInfo.xml", "<ComicInfo><Title>另一册图</Title></ComicInfo>"
        )
    out = BytesIO()
    with open_original(path, cid) as verified:
        replacement.replace(path)
        write_imported_comicinfo_cbz(out, original=verified, info={})
        verified.seek(0)
        assert verified.read() == verified_bytes
    with ZipFile(out) as result:
        assert xml_of(result).findtext("Title") == "港区底图"
        assert result.read("01/1.png") == sheet(1)
        assert "replacement.png" not in result.namelist()

    rejected = BytesIO()
    with (
        pytest.raises(ValueError, match="原文件内容与导入时不一致"),
        open_original(path, cid) as verified,
    ):
        write_imported_comicinfo_cbz(rejected, original=verified, info={})
    assert rejected.getvalue() == b""


def test_import_requires_a_readonly_stream_and_leaves_it_open_on_error(
    tmp_path, open_original
):
    path = original_at(tmp_path / "original.cbz", None)
    with pytest.raises(ValueError, match="只读"):
        write_imported_comicinfo_cbz(BytesIO(), original=path, info={})
    with path.open("r+b") as writable, pytest.raises(ValueError, match="只读"):
        write_imported_comicinfo_cbz(BytesIO(), original=writable, info={})

    cid = hashlib.sha256(path.read_bytes()).hexdigest()
    with open_original(path, cid) as verified:
        with pytest.raises(ValueError, match="阅读方向"):
            write_imported_comicinfo_cbz(
                BytesIO(), original=verified, info={}, direction="invalid"
            )
        verified.seek(0)
        assert hashlib.sha256(verified.read()).hexdigest() == cid


@pytest.mark.parametrize(
    "direction,manga",
    [("auto", "YesAndRightToLeft"), ("ltr", "Yes"), ("rtl", "YesAndRightToLeft")],
)
def test_imported_keeps_original_layout_publication_data_marks_and_input(
    tmp_path, direction, manga, open_original
):
    src = original_at(
        tmp_path / "original.cbz",
        """<ComicInfo xmlns:x="urn:survey">
        <Title>source</Title><Series>Coasts</Series><Number>007B</Number><Volume>2</Volume>
        <Year>2001</Year><Writer>Chart Office</Writer><Manga>YesAndRightToLeft</Manga>
        <Pages><Page Image="0" Type="FrontCover"/><Page Image="2" DoublePage="false" Bookmark="Tide"/></Pages>
        <Review>field copy</Review><x:Provenance code="one"/></ComicInfo>""",
    )
    original = src.read_bytes()
    with (
        src.open("rb") as stream,
        local_cbz.prepare_archive(tmp_path / "downloads", "survey.cbz", stream) as (
            stage,
            _,
            info,
        ),
        open_original(stage / "original.cbz", info["comic_id"]) as verified,
    ):
        info["chapters"][1]["double_pages"] = [0, 1]
        out = BytesIO()
        write_imported_comicinfo_cbz(
            out,
            original=verified,
            info=info,
            direction=direction,
            overrides={
                "title": "个人书名",
                "description": "港口 & 航道",
                "author": "ignored",
            },
        )
    assert out.tell() == 0 and src.read_bytes() == original
    with ZipFile(src) as old, ZipFile(out) as new:
        assert new.namelist() == [
            n if n != "metadata/ComicInfo.xml" else "ComicInfo.xml"
            for n in old.namelist()
        ]
        assert new.comment == old.comment
        for name in old.namelist()[:-1]:
            assert new.read(name) == old.read(name)
        root = xml_of(new)
        assert [
            root.findtext(k)
            for k in (
                "Title",
                "Series",
                "Number",
                "Volume",
                "Summary",
                "Writer",
                "PageCount",
                "Manga",
                "Review",
            )
        ] == [
            "个人书名",
            "Coasts",
            "007B",
            "2",
            "港口 & 航道",
            "Chart Office",
            "3",
            manga,
            "field copy",
        ]
        assert root.find("{urn:survey}Provenance").get("code") == "one"
        assert root.find('Pages/Page[@Image="1"]').get("DoublePage") == "true"
        assert root.find('Pages/Page[@Image="2"]').attrib == {
            "Image": "2",
            "DoublePage": "false",
            "Bookmark": "Tide",
        }


def test_import_without_xml_and_empty_personal_override(tmp_path, open_original):
    src = original_at(tmp_path / "original.cbz", None)
    out = BytesIO()
    with open_original(src, hashlib.sha256(src.read_bytes()).hexdigest()) as verified:
        write_imported_comicinfo_cbz(
            out,
            original=verified,
            info={"title": "现场图幅", "author": "乙", "intro": "底图"},
            overrides={"title": "", "description": ""},
            direction="rtl",
        )
    with ZipFile(out) as cbz:
        root = xml_of(cbz)
        assert [
            root.findtext(k)
            for k in ("Title", "Summary", "Writer", "PageCount", "Manga")
        ] == ["现场图幅", "底图", "乙", "3", "YesAndRightToLeft"]
        assert root.find("Volume") is None


def test_official_schema_and_independent_parser(survey, tmp_path, open_original):
    # Optional offline interoperability check. Supply the published 2.0 XSD at
    # https://github.com/anansi-project/comicinfo/blob/main/schema/v2.0/ComicInfo.xsd
    # and install comicapi 3.2.0 in a disposable environment. No remote validation.
    schema_path = os.environ.get("COMICINFO_V2_XSD")
    if not schema_path:
        pytest.skip("provide COMICINFO_V2_XSD for the independent schema/reader test")
    parser = pytest.importorskip("comicapi.comicarchive")
    schema_data = Path(schema_path).read_bytes()
    assert (
        hashlib.sha256(schema_data).hexdigest()
        == "3d9109effff705014f5f6076d92b0ad8c8dad90d993f2592d744c10bad45311c"
    )
    schema = etree.XMLSchema(etree.fromstring(schema_data))
    args, expected, _, _ = survey
    edition = tmp_path / "survey.cbz"
    with edition.open("w+b") as stream:
        write_comicinfo_cbz(stream, **args)
    imported = tmp_path / "survey-edited.cbz"
    with (
        open_original(
            edition, hashlib.sha256(edition.read_bytes()).hexdigest()
        ) as verified,
        imported.open("w+b") as stream,
    ):
        write_imported_comicinfo_cbz(
            stream, original=verified, info={}, overrides={"title": "校订测绘志"}
        )
    for path, title in [(edition, "港图 & <校订>"), (imported, "校订测绘志")]:
        with ZipFile(path) as cbz:
            schema.assertValid(xml_of(cbz))
        reader = parser.ComicArchive(path)
        assert reader.has_metadata(parser.MetaDataStyle.CIX)
        md = reader.read_cix()
        assert (md.title, md.series, md.volume, md.series_group, md.manga) == (
            title,
            "港区测绘志",
            12,
            "海道档案",
            "YesAndRightToLeft",
        )
        assert {c["person"] for c in md.credits if c["role"] == "Writer"} == {
            "甲",
            "乙",
        }
        assert md.page_count == reader.get_number_of_pages() == 13
        assert md.pages[10]["DoublePage"] and md.pages[12]["Bookmark"].endswith("附图")
        assert [reader.get_page(i) for i in range(md.page_count)] == expected
