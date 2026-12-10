"""Local audio-only 2.02 book with repeated titles and independent clip failures."""

import io
import math
import wave
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from test_audiobooks import API, commit, stage
from test_audiobooks import shelf as isolated_shelf

shelf = isolated_shelf
DAMAGED_SAMPLE = Path(__file__).parent / "fixtures/audiobooks/harbour-damaged.zip"


def sample_book():
    tracks = []
    for hz in (220, 440):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as stream:
            stream.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
            period = bytes(
                round(128 + 64 * math.sin(2 * math.pi * hz * i / 8000))
                for i in range(400)
            )
            stream.writeframes(period * 80)
        tracks.append(audio.getvalue())
    archive = io.BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as out:
        out.writestr(
            "book/ncc.html",
            """<html><head><meta name="dc:format" content="Daisy 2.02"/>
            <title>航海录音</title></head><body><h1><a href="a.smil#first">沿海</a></h1>
            <h2><a href="a.smil#first">上篇</a></h2><h3><a href="a.smil#first">海湾</a></h3>
            <h2><a href="a.smil#broken">停航</a></h2><h2><a href="a.smil#second">下篇</a></h2>
            <h3><a href="a.smil#second">海湾</a></h3>
            <h2><a href="https://example.invalid/b.smil">外部录音</a></h2></body></html>""".encode(),
        )
        out.writestr(
            "book/a.smil",
            """<smil><body><seq>
          <par id="first"><audio src="a.wav" clip-begin="npt=1s" clip-end="npt=2s"/></par>
          <par id="broken"><audio src="b.wav" clip-end="9s"/></par>
          <par id="second"><seq><audio src="b.wav" clip-begin="0.5s" clip-end="2.5s"/>
          <audio src="a.wav" clip-begin="2s" clip-end="4s"/></seq></par></seq></body></smil>""",
        )
        for name, track in zip(["a", "b"], tracks):
            out.writestr(f"book/{name}.wav", track)
    return archive.getvalue(), tracks


def test_local_tracks_ranges_and_heading_identity(shelf):
    client, _ = shelf
    raw, tracks = sample_book()
    preview = stage(client, "航海.zip", raw)
    assert preview.status_code == 200, preview.json
    book = commit(client, preview.json["token"]).json["book"]
    assert book["title"] == "航海录音"
    assert book["format"] == "daisy" and book["duration_ms"] == 5000
    assert [
        (n["level"], n["title"], n.get("start_ms")) for n in book["navigation"]
    ] == [
        (1, "沿海", 0),
        (2, "上篇", 0),
        (3, "海湾", 0),
        (2, "停航", None),
        (2, "下篇", 1000),
        (3, "海湾", 1000),
        (2, "外部录音", None),
    ]
    assert all(book["navigation"][i].get("error") for i in (3, 6))
    assert [s["track"] for s in book["segments"]] == [0, 1, 0]
    path = API + "/" + book["id"]
    for i, track in enumerate(tracks):
        response = client.get(f"{path}/tracks/{i}", headers={"Range": "bytes=44-63"})
        assert response.status_code == 206 and response.data == track[44:64]
        assert response.mimetype == "audio/wav"
    assert client.get(path + "/tracks/2").status_code == 404
    assert client.get(path + "/audio").status_code == 400


@pytest.mark.parametrize("damaged", [False, True], ids=["original", "partially-damaged"])
def test_keyboard_select_play_restore_across_tracks(reader_browser, shelf, damaged):
    from playwright.sync_api import expect
    from test_audiobooks_web import open_shelf, pick

    client, _ = shelf
    base, page = reader_browser
    raw = DAMAGED_SAMPLE.read_bytes() if damaged else sample_book()[0]
    open_shelf(base, page)
    pick(page, "航海.zip", raw)
    page.get_by_role("button", name="确认加入书架").click()
    page.get_by_role("link", name="航海录音").click()
    media = page.locator("audio")
    expect(page.locator("#play")).to_be_enabled()
    expect(
        page.get_by_role("button", name="2 级 · 沿海 / 停航", exact=False)
    ).to_be_disabled()
    if damaged:
        for title in ("Bad index", "Same index", "Bad recording"):
            expect(page.get_by_role("button", name=f"2 级 · 沿海 / {title}", exact=False)).to_be_disabled()
    second = page.get_by_role("button", name="3 级 · 沿海 / 下篇 / 海湾", exact=False)
    second.press("Enter")
    expect(second).to_have_attribute("aria-current", "true")
    page.wait_for_function(
        "document.querySelector('audio').currentSrc.endsWith('/tracks/1')"
    )
    assert abs(media.evaluate("e => e.currentTime") - 0.5) < 0.02
    from test_audiobooks_web import decoded_audio

    assert abs(decoded_audio(page)["hz"] - 440) <= 2
    play = page.locator("#play")
    play.press("Enter")
    page.wait_for_function("document.querySelector('audio').currentTime > 1")
    play.press("Enter")
    expect(page.locator("#message")).to_contain_text("已保存")
    key = page.url.split("/")[-1]
    saved = client.get(API + "/" + key).json["book"]["position_ms"]
    assert 1450 <= saved < 3000
    page.reload()
    expect(page.locator("#play")).to_be_enabled()
    expect(second).to_have_attribute("aria-current", "true")
    assert media.evaluate("e => e.currentSrc").endswith("/tracks/1")
    assert abs(media.evaluate("e => e.currentTime") * 1000 - (saved - 500)) < 5
    play.press("Enter")
    page.wait_for_function(
        "document.querySelector('audio').currentSrc.endsWith('/tracks/0') && document.querySelector('audio').currentTime > 2"
    )


def test_archive_with_no_local_playable_audio_leaves_no_edition(shelf):
    client, root = shelf
    raw, _ = sample_book()
    output = io.BytesIO()
    with ZipFile(io.BytesIO(raw)) as source, ZipFile(output, "w") as partial:
        for member in source.namelist():
            if not member.endswith(".wav"):
                partial.writestr(member, source.read(member))
    res = stage(client, "缺失录音.zip", output.getvalue())
    assert res.status_code == 400 and "没有可播放" in res.json["error"]
    assert not list((root / "audiobooks/media").iterdir())
    assert client.get(API).json["books"] == []


def test_damaged_resources_leave_other_sections_readable(shelf):
    client, _ = shelf
    _, tracks = sample_book()
    # This fixture has a bad SMIL CRC and a WAV declaring a zero sample rate.
    damaged = DAMAGED_SAMPLE.read_bytes()
    preview = stage(client, "damaged.zip", damaged)
    assert preview.status_code == 200, preview.get_data(as_text=True)
    book = commit(client, preview.json["token"]).json["book"]
    assert book["duration_ms"] == 5000
    for node in book["navigation"][-3:]:
        assert node["error"] and "start_ms" not in node
    response = client.get(f"{API}/{book['id']}/tracks/1")
    assert response.status_code == 200 and response.data == tracks[1]
