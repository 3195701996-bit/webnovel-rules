"""Whole-file inventory uses synthetic editions and temporary library roots."""

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

from server import library_originals as inventory


def write_manifest(folder, name, record):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def downloaded(source="press"):
    return {
        "book": {"name": "Harbour survey", "source_uid": source,
                 "book_url": "https://example.invalid/private?access=hidden"},
        "chapters": [{"name": "Measurements", "url": "https://example.invalid/ch/1"}],
    }


def test_current_imports_yield_only_the_persisted_original(isolated_comic_library, monkeypatch):
    from test_cbz_import import archive, png
    from test_epub_import import illustrated_epub

    from server import novel_api

    client, root = isolated_comic_library
    books, downloads = root / "books", root / "downloads"
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    expected = {}
    for fmt, raw, title in (
        ("txt", b"Harbour survey, west station.", "survey"),
        ("epub", illustrated_epub(), "图文测试书"),
        ("cbz", archive([("station/1.png", png("navy"))]), "survey"),
    ):
        name = "survey." + fmt
        endpoint = "/api/manga/import" if fmt == "cbz" else "/api/books/import"
        response = client.post(endpoint, query_string={"filename": name}, data=raw)
        assert response.status_code == 201
        key = response.json["key"]
        if fmt == "cbz":
            directory = downloads / "local_cbz" / key
            location = {"kind": "manga", "source": "local_cbz", "comic": key}
        else:
            directory = books / key
            location = {"kind": "novel", "key": key}
            (directory / "book.txt").write_bytes(b"regenerated edition")
        # An export beside an import does not create a second edition.
        (directory / ("export." + fmt)).write_bytes(raw)
        path = directory / ("original." + fmt)
        expected[path] = dict(**location, title=title, filename=name)
        assert path.read_bytes() == raw
    assert dict(inventory.original_files(books, downloads)) == expected


def test_old_keys_same_bytes_and_private_metadata(tmp_path):
    books, downloads = tmp_path / "books", tmp_path / "downloads"
    data = b"survey"
    name = "station notes.TXT"
    novel = {
        "book": {"name": "Survey", "intro": "private description"},
        "local_import": {"format": "txt", "sha256": "f" * 64,
                         "filename": r"C:\Private\Account\station notes.TXT"},
        "chapters": [{"name": "private annotation"}],
    }
    expected = {}
    for key in ("west", "east"):
        folder = books / key
        write_manifest(folder, "_state.json", novel)
        path = folder / "original.txt"
        path.write_bytes(data)
        expected[path] = {"kind": "novel", "key": key, "title": "Survey", "filename": name}
    # Older offline libraries can lack the optional import-registration marker
    # and can use a different directory key from a historical catalog ID.
    for key in ("west", "east"):
        folder = downloads / "local_cbz" / key
        record = {"comic_id": "historical-id", "title": "/private/account/Survey",
                  "filename": "/private/account/Survey.cbz", "chapters": [{"id": "west"}]}
        write_manifest(folder, "_info.json", record)
        path = folder / "original.cbz"
        path.write_bytes(data)
        expected[path] = {"kind": "manga", "source": "local_cbz", "comic": key,
                          "title": "Survey", "filename": "Survey.cbz"}
    assert dict(inventory.original_files(books, downloads)) == expected


def test_downloaded_novels_use_only_existing_whole_file(tmp_path):
    books, downloads = tmp_path / "books", tmp_path / "downloads"
    expected = {}
    for key in ("press_a", "press_b", "no_export"):
        folder = books / key
        write_manifest(folder, "_state.json", downloaded(key))
        (folder / "chapter.cache").write_bytes(b"chapter")
        (folder / "original.txt").write_bytes(b"stray")
        if key != "no_export":
            path = folder / "book.txt"
            path.write_bytes(b"Identical survey from two sources.")
            expected[path] = {"kind": "novel", "key": key, "title": "Harbour survey",
                              "filename": "book.txt", "file_role": "compiled"}
    before = {p: p.stat().st_mtime_ns for p in books.rglob("*")}
    assert dict(inventory.original_files(books, downloads)) == expected
    assert before == {p: p.stat().st_mtime_ns for p in books.rglob("*")}


@pytest.mark.parametrize("upload", [{}, {"filename": None}, {"filename": ["private"]}])
def test_missing_or_malformed_filename_uses_disk_basename(tmp_path, upload):
    books, downloads = tmp_path / "books", tmp_path / "downloads"
    novel = books / "migrated"
    state = dict(downloaded(), local_import={"format": "epub", **upload})
    write_manifest(novel, "_state.json", state)
    (novel / "original.epub").write_bytes(b"retained")
    (novel / "book.txt").write_bytes(b"compiled")
    comic = downloads / "local_cbz" / "migrated"
    write_manifest(comic, "_info.json", {"title": "Survey", "comic_id": "migrated", **upload})
    (comic / "original.cbz").write_bytes(b"retained")
    assert [(path.name, row["filename"]) for path, row in inventory.original_files(books, downloads)] == [
        ("original.epub", "original.epub"), ("original.cbz", "original.cbz")]


def test_scratch_cache_and_other_sources_do_not_count(tmp_path):
    books, downloads = tmp_path / "books", tmp_path / "downloads"
    for folder in (books / ".import-pending" / "book", books / ".txt-chapters-old",
                   books / "restoring.repair_old", tmp_path / "trash" / "old"):
        write_manifest(folder, "_state.json", downloaded())
        (folder / "book.txt").write_bytes(b"private")
    for folder in (downloads / "remote" / "one", tmp_path / "cache" / "local_cbz" / "one",
                   tmp_path / ".cbz-stage" / "book", downloads / "local_cbz" / ".partial"):
        write_manifest(folder, "_info.json", {"source": "local_cbz", "comic_id": "one"})
        (folder / "original.cbz").write_bytes(b"private")
    assert list(inventory.original_files(books, downloads)) == []


def test_malformed_candidates_are_anonymous_and_independent(tmp_path):
    books, downloads = tmp_path / "books", tmp_path / "downloads"
    bad = [
        None, {"book": [], "chapters": [{}]}, {"book": {}, "chapters": [None]},
        {"book": {"name": "Survey"}, "chapters": []},
        {"book": {"name": "Survey"}, "chapters": [{}]},
        dict(downloaded(), local_import=[]), dict(downloaded(), local_import={"format": "../private"}),
        dict(downloaded(), local_import={"format": "txt"}),  # original missing, compiled exists
        {"book": {"source_uid": "local", "book_url": "urn:webnovel:local:old"}, "chapters": [{}]},
    ]
    for index, record in enumerate(bad):
        folder = books / str(index)
        write_manifest(folder, "_state.json", record)
        (folder / "book.txt").write_bytes(b"private")
    damaged_import = books / ("local_" + "a" * 64)
    write_manifest(damaged_import, "_state.json", {"book": {"name": "Survey"}, "chapters": [{"name": "West"}]})
    (damaged_import / "book.txt").write_bytes(b"generated")
    for key, raw in (("broken", b"{"), ("missing", None), ("not-a-map", b"[]"),
                     ("wrong-source", b'{"source":"remote","comic_id":"other"}')):
        folder = downloads / "local_cbz" / key
        folder.mkdir(parents=True)
        if raw is not None:
            (folder / "_info.json").write_bytes(raw)
        (folder / "original.cbz").write_bytes(b"stray")
    valid = books / "ok"
    write_manifest(valid, "_state.json", downloaded())
    (valid / "book.txt").write_bytes(b"survey")
    results = list(inventory.original_files(books, downloads))
    assert results.count((None, None)) == len(bad) + 5
    assert [path for path, _ in results if path] == [valid / "book.txt"]


@pytest.mark.parametrize("portable", [False, True])
@pytest.mark.parametrize("layer", ["root", "source", "edition", "manifest", "original"])
def test_no_symlinks_from_the_configured_root(tmp_path, layer, portable, monkeypatch):
    if portable:
        monkeypatch.setattr(inventory, "_DIRECTORY_FDS", False)
    root = tmp_path / "store" / "downloads"
    folder = root / "local_cbz" / "survey"
    info = write_manifest(folder, "_info.json", {"source": "local_cbz", "comic_id": "survey"})
    original = folder / "original.cbz"
    original.write_bytes(b"private")
    link = {"root": root, "source": folder.parent, "edition": folder,
            "manifest": info, "original": original}[layer]
    target = tmp_path / "outside"
    link.rename(target)
    link.symlink_to(target, target_is_directory=target.is_dir())
    assert list(inventory.original_files(tmp_path / "books", root)) == [(None, None)]


@pytest.mark.parametrize("portable", [False, True])
def test_trusted_parent_alias_with_real_managed_roots(tmp_path, portable, monkeypatch):
    real = tmp_path / "real"
    alias = tmp_path / "os-alias"
    real.mkdir()
    alias.symlink_to(real, target_is_directory=True)
    work = real / "books" / "old"
    write_manifest(work, "_state.json", downloaded())
    (work / "book.txt").write_bytes(b"survey")
    if portable:
        monkeypatch.setattr(inventory, "_DIRECTORY_FDS", False)
        monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
        monkeypatch.delattr(os, "O_DIRECTORY", raising=False)
        real_open, real_scandir = os.open, os.scandir

        def path_open(path, flags):
            assert not isinstance(path, int)
            return real_open(path, flags)

        def path_scandir(path):
            assert not isinstance(path, int)
            return real_scandir(path)

        monkeypatch.setattr(os, "open", path_open)
        monkeypatch.setattr(os, "scandir", path_scandir)
    (path, location), = inventory.original_files(alias / "books", alias / "downloads")
    assert path == alias / "books" / "old" / "book.txt"
    assert location["file_role"] == "compiled"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS system directory alias")
def test_macos_tmp_alias():
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        folder = root / "books" / "west"
        write_manifest(folder, "_state.json", downloaded())
        (folder / "book.txt").write_bytes(b"survey")
        (path, location), = inventory.original_files(root / "books", root / "downloads")
        assert path == folder / "book.txt"
        assert location["key"] == "west"


@pytest.mark.parametrize("component", ["_state.json", "book.txt"])
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no POSIX FIFOs")
def test_special_manifest_and_payload_do_not_block(tmp_path, component):
    books = tmp_path / "books"
    folder = books / "survey"
    write_manifest(folder, "_state.json", downloaded())
    (folder / "book.txt").write_bytes(b"survey")
    path = folder / component
    path.unlink()
    os.mkfifo(path)
    assert list(inventory.original_files(books, tmp_path / "downloads")) == [(None, None)]


@pytest.mark.parametrize("portable", [False, True])
def test_open_library_file_streams_only_managed_files(tmp_path, monkeypatch, portable):
    if portable:
        monkeypatch.setattr(inventory, "_DIRECTORY_FDS", False)
    monkeypatch.chdir(tmp_path)
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    root = alias / "downloads"
    work = root / "local_cbz" / "survey"
    work.mkdir(parents=True)
    page = work / "chart.png"
    page.write_bytes(b"sample bytes")
    for base, path in ((root, page), (root, page.relative_to(root)),
                       (Path("downloads"), page.relative_to(alias))):
        with inventory.open_library_file(base, path) as stream:
            assert os.path.samestat(os.fstat(stream.fileno()), page.lstat())
            assert stream.read(3) == b"sam"
            assert stream.read() == b"ple bytes"
        assert stream.closed
    linked = work / "linked"
    linked.symlink_to(page)
    for invalid in (root, tmp_path / "elsewhere", Path("../private"), linked, page.parent):
        with pytest.raises(OSError), inventory.open_library_file(root, invalid):
            pytest.fail("opened an invalid library path")


@pytest.mark.parametrize("portable", [False, True])
@pytest.mark.parametrize("layer", ["root", "work", "file"])
def test_open_library_file_rejects_replacement_before_return(tmp_path, monkeypatch, portable, layer):
    if portable:
        monkeypatch.setattr(inventory, "_DIRECTORY_FDS", False)
    root = tmp_path / "books"
    work = root / "west"
    work.mkdir(parents=True)
    path = work / "original.txt"
    path.write_bytes(b"survey")
    target = {"root": root, "work": work, "file": path}[layer]
    with (pytest.raises(OSError, match="changed|replaced"),
          inventory.open_library_file(root, path) as stream):
        try:
            target.rename(tmp_path / "former")
        except PermissionError:
            if os.name == "nt":
                pytest.skip("filesystem locks the open file against renaming")
            raise
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"private")
        # Reading uses the descriptor that was opened and verified.
        assert stream.read() == b"survey"
    assert stream.closed


def test_portable_open_checks_descriptor_before_reading(tmp_path, monkeypatch):
    root = tmp_path / "books"
    root.mkdir()
    path = root / "book.txt"
    path.write_bytes(b"survey")
    other = tmp_path / "unrelated.txt"
    other.write_bytes(b"private")
    original_open = os.open

    def replaced_open(name, flags):
        assert name == path
        return original_open(other, flags)

    monkeypatch.setattr(inventory, "_DIRECTORY_FDS", False)
    monkeypatch.setattr(os, "open", replaced_open)
    with pytest.raises(OSError), inventory.open_library_file(root, path):
        pytest.fail("yielded an unverified descriptor")
