"""Generated StarDict inputs, including a dictzip member with an RA chunk table."""

from concurrent.futures import ThreadPoolExecutor
import gzip
from io import BytesIO
import sqlite3
import struct
import zlib

import pytest
from werkzeug.datastructures import MultiDict

import test_book_transfer

fixture_libraries = test_book_transfer.libraries
API = "/api/offline-dictionaries"


def dictzip(raw):
    compressor = zlib.compressobj(wbits=-15)
    chunks = []
    for pos in range(0, len(raw), 64):
        chunks.append(compressor.compress(raw[pos : pos + 64]) + compressor.flush(zlib.Z_FULL_FLUSH))
    table = struct.pack("<HHH", 1, 64, len(chunks)) + b"".join(
        struct.pack("<H", len(c)) for c in chunks
    )
    extra = b"RA" + struct.pack("<H", len(table)) + table
    header = b"\x1f\x8b\x08\x04" + bytes(6) + struct.pack("<H", len(extra)) + extra
    return (
        header + b"".join(chunks) + compressor.flush() + struct.pack("<II", zlib.crc32(raw), len(raw))
    )


def parts(rows=None, synonyms=None, *, sequence="h", wide=True, compressed=False, title="航海词典"):
    if rows is None:
        rows = [
            ("Bank", "<p>河岸</p>"),
            ("Bank", "<b>银行</b>"),
            ("Pier", "码头"),
            ("潮汐", "海水的周期性涨落"),
            ("臺", "高而平的建筑"),
            ("測繪", "测量并绘图"),
        ]
    if synonyms is None:
        synonyms = [("台", 4), ("测绘", 5), ("岸", 0), ("岸", 1)]
    idx, data = bytearray(), bytearray()
    for word, definition in rows:
        chunk = definition.encode() if isinstance(definition, str) else definition
        idx += word.encode() + b"\0" + struct.pack(">QI" if wide else ">II", len(data), len(chunk))
        data.extend(chunk)
    fmt = "3.0.0" if wide else "2.4.2"
    meta = [
        "StarDict's dict ifo file",
        "version=" + fmt,
        "bookname=" + title,
        f"wordcount={len(rows)}",
        f"idxfilesize={len(idx)}",
    ]
    if wide:
        meta.append("idxoffsetbits=64")
    if sequence:
        meta.append("sametypesequence=" + sequence)
    files = {}
    if synonyms:
        meta.append(f"synwordcount={len(synonyms)}")
        files["syn"] = b"".join(s.encode() + b"\0" + struct.pack(">I", i) for s, i in synonyms)
    files["ifo"] = ("\n".join(meta) + "\n").encode()
    files["idx.gz" if compressed else "idx"] = gzip.compress(idx) if compressed else bytes(idx)
    files["dict.dz" if compressed else "dict"] = dictzip(data) if compressed else bytes(data)
    return files


def upload(c, files, base="survey"):
    fields = MultiDict([("files", (BytesIO(value), base + "." + k)) for k, value in files.items()])
    return c.post(API + "/import", data=fields, content_type="multipart/form-data")


@pytest.fixture
def shelf(fixture_libraries):
    c, use = fixture_libraries
    return c, use("dictionary")


def find(c, q, **args):
    return c.get(API + "/lookup", query_string=dict(q=q, **args))


def test_dictzip_synonyms_multiple_senses_and_idempotent_reopen(shelf):
    c, root = shelf
    info = upload(c, parts(compressed=True))
    assert info.status_code == 201, info.json
    d = info.json["dictionary"]
    assert d["word_count"] == 6 and d["synonym_count"] == 4
    again = upload(c, parts(), "renamed")
    assert again.status_code == 200 and not again.json["created"] and again.json["dictionary"] == d
    for q in ["BANK", "ｂａｎｋ", "岸"]:
        result = find(c, q).json
        assert [row["definition"] for row in result["results"]] == ["河岸", "银行"]
        assert result["next_offset"] is None
    assert find(c, "测绘").json["results"][0]["word"] == "測繪"
    assert find(c, "潮").json["results"] == []
    with sqlite3.connect(f"file:{root}/offline-dictionaries.sqlite3?mode=ro", uri=True) as native:
        rows = native.execute(
            """SELECT word,definition FROM terms JOIN entries USING(dict_id,ordinal)
                                  WHERE term=? AND dict_id=? ORDER BY ordinal""",
            ("bank", d["id"]),
        ).fetchall()
        assert rows == [("Bank", "河岸"), ("Bank", "银行")]
        assert native.execute("PRAGMA user_version").fetchone()[0] == 1
    page = c.get(API + "/" + d["id"] + "/entries").json
    assert page["entries"][0]["terms"] == ["bank", "岸"] and page["next_offset"] is None
    assert find(c, " ", id=d["id"]).status_code == 400
    assert find(c, "台", offset="-1").status_code == 400
    assert c.delete(API + "/" + d["id"]).json["removed"]
    assert not c.delete(API + "/" + d["id"]).json["removed"]
    assert find(c, "Bank", id=d["id"]).status_code == 404
    assert find(c, "Bank").json["results"] == []


def test_field_framing_plain_text_and_pagination(shelf):
    c, _ = shelf
    raw = (
        b"mplain\0P" + struct.pack(">I", 3) + b"binh<p>water &amp; salt</p><script>ignored()</script>\0"
    )
    a = upload(c, parts([("port", raw)] * 22, [], wide=False, sequence="")).json["dictionary"]
    b = upload(c, parts([("port", b"sound\0meaning")], [], wide=False, sequence="tm")).json[
        "dictionary"
    ]
    assert a["name"] == b["name"] and a["id"] != b["id"]
    p = find(c, "PORT", id=a["id"]).json
    assert p["next_offset"] == 20 and p["results"][0]["definition"] == "plain\nwater & salt"
    assert [r["ordinal"] for r in find(c, "port", id=a["id"], offset=20).json["results"]] == [20, 21]
    assert find(c, "port", id=b["id"]).json["results"][0]["definition"] == "sound\nmeaning"


@pytest.mark.parametrize(
    "bad", ["missing", "offset", "truncated", "syn", "utf8", "count", "oversize", "mixed"]
)
def test_failed_import_rolls_back_and_can_retry(shelf, bad, monkeypatch):
    from engine import stardict

    c, _ = shelf
    old = upload(c, parts()).json["dictionary"]
    files = parts(title="第二版", compressed=bad == "truncated")
    if bad == "missing":
        del files["ifo"]
    elif bad == "offset":
        files["idx"] = files["idx"][:-4] + b"\xff" * 4
    elif bad == "truncated":
        files["dict.dz"] = files["dict.dz"][:-6]
    elif bad == "syn":
        files["syn"] = files["syn"][:-4] + struct.pack(">I", 999)
    elif bad == "utf8":
        files["dict"] = b"\xff" + files["dict"][1:]
    elif bad == "count":
        files["ifo"] = files["ifo"].replace(b"wordcount=6", b"wordcount=9")
    elif bad == "oversize":
        monkeypatch.setitem(stardict.LIMITS, "dict", 8)
    elif bad == "mixed":
        files["idx.gz"] = gzip.compress(files["idx"])
    response = upload(c, files)
    assert response.status_code in (400, 413) and response.json["ok"] is False
    assert c.get(API).json["dictionaries"] == [old]
    if bad == "oversize":
        monkeypatch.setitem(stardict.LIMITS, "dict", 512 * stardict.MiB)
    # All entries, aliases and metadata from a failed install roll back together.
    assert find(c, "bank").json["results"][0]["dictionary_id"] == old["id"]
    assert upload(c, parts(title="第二版")).status_code == 201


def test_concurrent_import_and_cross_library_isolation(fixture_libraries):
    from app import app

    c, use = fixture_libraries
    use("first")
    with ThreadPoolExecutor(max_workers=3) as pool:
        statuses = list(pool.map(lambda _: upload(app.test_client(), parts()).status_code, range(3)))
    assert sorted(statuses) == [200, 200, 201]
    use("other")
    assert c.get(API).json["dictionaries"] == []
    assert find(c, "bank").json["results"] == []


def _interrupt_install(directory, raw):
    import os
    from engine import offline_dictionaries, stardict

    populate = stardict.populate

    def interrupted(db, *args):
        db.execute("PRAGMA cache_size=5")
        written = 0

        def trace(statement):
            nonlocal written
            if statement.startswith("INSERT INTO terms"):
                written += 1
                if written == 250:
                    os._exit(17)

        db.set_trace_callback(trace)
        populate(db, *args)

    stardict.populate = interrupted
    offline_dictionaries.install(directory, [(f"新版本.{ext}", BytesIO(b)) for ext, b in raw.items()])


def test_process_interruption_recovers_old_index_and_retries(shelf):
    import multiprocessing

    c, root = shelf
    first = upload(c, parts()).json["dictionary"]
    raw = parts([("port", "潮汐测绘资料" * 90)] * 300, [], sequence="m")
    process = multiprocessing.get_context("spawn").Process(target=_interrupt_install, args=(root, raw))
    process.start()
    try:
        process.join(20)
        assert process.exitcode == 17
    finally:
        if process.is_alive():
            process.terminate()
            process.join()
    assert c.get(API).json["dictionaries"] == [first]
    assert find(c, "port").json["results"] == []
    again = upload(c, raw)
    assert again.status_code == 201
    assert (
        find(c, "port", id=again.json["dictionary"]["id"], offset=299).json["results"][0]["ordinal"]
        == 299
    )
