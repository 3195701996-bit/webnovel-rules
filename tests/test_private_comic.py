"""An actual SMB CBZ: index-only, jump straight to one image, no whole-file staging."""
from io import BytesIO
import random
import struct
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from PIL import Image
import pytest

from engine import private_comic as comic, private_dav as dav
from engine.remote_file import MAX_INDEX, RemoteFile
from test_private_smb import server as server, directory


def row(server, name):
    client = directory(server)
    item = next(r for r in client.page([], "")["items"] if r["name"] == name)
    return client, [name], item["etag"], item["size"]


def sample(server, compression=ZIP_STORED):
    pages = []
    for seed in (65, 66, 67):
        image = Image.frombytes("RGB", (128, 128), random.Random(seed).randbytes(128 * 128 * 3))
        output = BytesIO()
        image.save(output, "PNG")
        pages.append(output.getvalue())
    target = server.share / "海岸画册.cbz"
    with ZipFile(target, "w", compression=compression) as book:
        book.writestr("第01话/01.png", pages[0])
        book.writestr("非图片数据.bin", bytes(2 << 20))
        book.writestr("第02卷/01.png", pages[1])
        book.writestr("第02卷/02.png", pages[2])
    return target, pages[2]


@pytest.mark.parametrize("compression", [ZIP_STORED, ZIP_DEFLATED])
def test_actual_smb_index_then_selected_page_does_not_read_other_members(server, monkeypatch, compression):
    from smbprotocol.open import Open
    target, original = sample(server, compression)
    client, path, version, size = row(server, target.name)
    reads = []
    original_read = Open.read
    def observed(self, offset, length, *args, **kwargs):
        reads.append((offset, length))
        return original_read(self, offset, length, *args, **kwargs)
    monkeypatch.setattr(Open, "read", observed)
    meta = comic.catalog(client, path, version, size)
    assert [r["name"] for r in meta["chapters"]] == ["第02卷", "第01话"]
    assert sum(length for _, length in reads) < 4096
    reads.clear()
    chapter = meta["chapters"][0]
    data, mime, width, height = comic.page(client, path, version, size, chapter["id"], 1)
    assert data == original and mime == "image/png" and (width, height) == (128, 128)
    assert sum(length for _, length in reads) < len(original) + 8192
    with ZipFile(target) as book:
        unwanted = book.getinfo("非图片数据.bin")
        # No requested byte interval crosses the middle of the unselected data.
        middle = unwanted.header_offset + 30 + len(unwanted.filename.encode("utf-8")) + unwanted.compress_size // 2
        assert all(not start <= middle < start + length for start, length in reads)
    assert not list(server.root.glob("*.part"))


def test_actual_smb_page_revision_cannot_mix_with_a_changed_archive(server):
    target, _ = sample(server)
    client, path, version, size = row(server, target.name)
    meta = comic.catalog(client, path, version, size)
    with target.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(dav.DavError) as changed:
        comic.page(client, path, version, size, meta["chapters"][0]["id"], 0)
    assert changed.value.status == 409


@pytest.mark.parametrize("chosen", [True, False])
def test_actual_smb_corrupt_member_only_blocks_that_page(server, chosen):
    target, original = sample(server)
    with ZipFile(target) as book:
        member = book.getinfo("第02卷/02.png" if chosen else "第01话/01.png")
        offset = member.header_offset + 30 + len(member.filename.encode("utf-8")) + len(member.extra)
    with target.open("r+b") as output:
        output.seek(offset + 32)
        value = output.read(1)
        output.seek(offset + 32)
        output.write(bytes([value[0] ^ 1]))
    client, path, version, size = row(server, target.name)
    meta = comic.catalog(client, path, version, size)
    if chosen:
        with pytest.raises(dav.DavError) as invalid:
            comic.page(client, path, version, size, meta["chapters"][0]["id"], 1)
        assert invalid.value.status == 422
    else:
        assert comic.page(client, path, version, size, meta["chapters"][0]["id"], 1)[0] == original


def test_actual_smb_malicious_large_directory_is_bounded_before_body_read(server, monkeypatch):
    from smbprotocol.open import Open
    target = server.share / "oversized-index.cbz"
    size = 16 << 20
    with target.open("wb") as output:
        output.truncate(size)
        output.seek(size - 22)
        output.write(struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 1, 1,
                                 MAX_INDEX + 1, size - 22 - MAX_INDEX - 1, 0))
    client, path, version, size = row(server, target.name)
    reads = []
    original = Open.read
    def observed(self, offset, length, *args, **kwargs):
        reads.append(length)
        return original(self, offset, length, *args, **kwargs)
    monkeypatch.setattr(Open, "read", observed)
    with pytest.raises(dav.DavError) as invalid:
        comic.catalog(client, path, version, size)
    assert invalid.value.status == 413 and sum(reads) < 1024


def test_remote_seek_and_short_chunks_are_exact_and_bounded():
    raw = b"0123456789"
    calls = []
    def short(offset, length):
        calls.append((offset, length))
        return raw[offset:offset + min(length, 2)]
    with RemoteFile(len(raw), short) as file:
        assert file.seek(-4, 2) == 6 and file.read(3) == b"678" and file.tell() == 9
        assert file.read() == b"9" and file.read(3) == b""
        file.seek(2)
        out = bytearray(4)
        assert file.readinto(out) == 4 and out == b"2345"
        with pytest.raises(dav.DavError):
            file.seek(-1)
    assert calls == [(6, 3), (8, 1), (9, 1), (2, 4), (4, 2)]
    with pytest.raises(ValueError):
        file.read(1)


def test_remote_zero_or_excess_bytes_are_not_silently_accepted():
    for result in (b"", b"toolong"):
        with RemoteFile(3, lambda *_: result) as file:
            with pytest.raises(dav.DavError) as failure:
                file.read(3)
            assert failure.value.status == 409
