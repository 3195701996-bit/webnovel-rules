"""A real PCM track in a two-document EPUB exercises SMIL sync and HTTP seeks."""

import io
import json
import math
import struct
import wave

import pytest
from test_epub_import import illustrated_epub

from engine import epub_narration, publisher_layout
from engine.local_books import import_local_novel
from server import novel_api


def wav(hz):
    out = io.BytesIO()
    with wave.open(out, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(
            b"".join(
                struct.pack("<h", round(9000 * math.sin(i * math.tau * hz / 8000)))
                for i in range(16000)
            )
        )
    return out.getvalue()


def narrated_epub():
    one, two = wav(220), wav(440)
    package = """<package><metadata><title>潮汐旁白</title></metadata><manifest>
        <item id="t" href="t.xhtml" media-type="application/xhtml+xml" media-overlay="sm"/>
        <item id="end" href="end.xhtml" media-type="application/xhtml+xml" media-overlay="sm2"/>
        <item id="sm" href="timing/main.smil" media-type="application/smil+xml"/>
        <item id="sm2" href="timing/end.smil" media-type="application/smil+xml"/>
        <item id="a1" href="sound/one.wav" media-type="audio/wav"/>
        <item id="a2" href="sound/two.wav" media-type="audio/wav"/>
        <item id="nav" href="toc" media-type="application/xhtml+xml" properties="nav"/>
        </manifest><spine><itemref idref="t"/><itemref idref="end"/></spine></package>"""

    def par(fragment, file, begin, end="", document="t.xhtml"):
        tail = f'clipEnd="{end}"' if end else ""
        return f'<par><text src="../{document}#{fragment}"/><audio src="../sound/{file}.wav" clipBegin="{begin}" {tail}/></par>'

    def smil(seq):
        return f'<smil xmlns="http://www.w3.org/ns/SMIL"><body><seq>{seq}</seq></body></smil>'

    clips = [
        par("a", "one", "0s", "700ms"),
        par("b", "one", "00:00.700", "00:00:01.5"),
        par("c", "two", "0", "1.8s"),
        par("bad", "one", "-1s"),
        par("dupe", "two", "0s"),
        par("a", "missing", "0s"),
        '<par><text src="../t.xhtml#a"/><audio src="https://invalid.example/remote.mp3"/></par>',
    ]
    raw = illustrated_epub(
        extra={
            "Book/book.opf": package,
            "Book/timing/main.smil": smil("".join(clips)),
            "Book/timing/end.smil": smil(
                par("final", "two", "0.5s", document="end.xhtml")
            ),
            "Book/t.xhtml": '<html><body><h2 id="one">第一章</h2><p><span id="a">潮水上涨。</span><span id="b">浮标摇动。</span></p><h2 id="two">第二章</h2><p id="c">潮水退去。</p><p id="dupe">重名</p><p id="dupe">同名</p></body></html>',
            "Book/end.xhtml": '<html><body><p id="final">最后一声潮音。</p></body></html>',
            "Book/sound/one.wav": one,
            "Book/sound/two.wav": two,
        }
    )
    return raw, one


@pytest.fixture
def narration(tmp_path, monkeypatch):
    from app import app

    books = tmp_path / "books"
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    raw, sound = narrated_epub()
    key = import_local_novel(books, "潮汐旁白.epub", io.BytesIO(raw))["key"]
    saved = json.loads((books / key / "_state.json").read_text())
    client = app.test_client()
    book = f"/api/books/{key}"

    def view(index):
        response = client.get(
            book + "/publisher-layout",
            query_string={"chapter_url": saved["chapters"][index]["url"]},
        )
        assert response.status_code == 200
        doc = response.json["document"]
        response = client.get(book + "/narration", query_string={"document": doc})
        assert response.status_code == 200, response.data
        return response.json

    return client, books / key, view, saved, sound


def test_real_cues_split_document_and_precise_times(narration):
    _, _, view, saved, _ = narration
    data = view(0)
    cues = data["cues"]
    assert data["edition"] == saved["local_import"]["sha256"]
    assert data["skipped"] == 4
    assert [(r["text"], r["begin"], r["end"]) for r in cues] == [
        ("潮水上涨。", 0, 0.7),
        ("浮标摇动。", 0.7, 1.5),
        ("潮水退去。", 0, 1.8),
    ]
    assert [c["anchor"] for c in cues] == [
        publisher_layout.anchor_id(x) for x in ("a", "b", "c")
    ]
    assert len({r["id"] for r in cues}) == 3
    assert cues[0]["src"] == cues[1]["src"] != cues[2]["src"]
    assert cues[0]["chapter_url"] == saved["chapters"][0]["url"]
    assert cues[2]["chapter_url"] == saved["chapters"][1]["url"]
    assert view(1) == data
    last = view(2)
    assert data["next_chapter_url"] == saved["chapters"][2]["url"]
    assert last["cues"][0]["end"] is None
    assert last["cues"][0]["src"] == cues[2]["src"]
    assert (
        last["previous_chapter_url"] == saved["chapters"][1]["url"]
        and last["next_chapter_url"] is None
    )


def test_http_audio_binary_ranges_head_and_original_identity(narration):
    client, folder, view, _, raw = narration
    src = view(0)["cues"][0]["src"]
    with client.get(src) as r:
        assert r.status_code == 200 and r.data == raw and r.mimetype == "audio/wav"
        tag = r.headers["ETag"]
        assert r.headers["Accept-Ranges"] == "bytes"
    with client.get(src, headers={"Range": "bytes=319-405"}) as r:
        assert r.status_code == 206 and r.data == raw[319:406]
        assert r.headers["Content-Range"] == f"bytes 319-405/{len(raw)}"
    response = client.head(src, headers={"Range": "bytes=-32"})
    assert (
        response.status_code == 206
        and not response.data
        and response.content_length == 32
    )
    assert client.get(src, headers={"If-None-Match": tag}).status_code == 304
    assert client.get(src, headers={"Range": "bytes=500000-"}).status_code == 416
    assert client.get(src.rsplit("/", 1)[0] + "/wrong-edition").status_code == 404
    (folder / "original.epub").write_bytes(b"changed original")
    assert client.get(src, headers={"If-None-Match": tag}).status_code == 409


@pytest.mark.parametrize(
    "value,seconds",
    [
        ("01:01:01.25", 3661.25),
        ("01:03", 63),
        ("0.1min", 6),
        ("1.5h", 5400),
        ("25ms", 0.025),
    ],
)
def test_clock(value, seconds):
    assert epub_narration.clock(value) == seconds


@pytest.mark.parametrize("value", ["-1", "NaN", "1m", "00:63.1", "0:60:00", "inf", ""])
def test_bad_clock(value):
    with pytest.raises(ValueError):
        epub_narration.clock(value)
