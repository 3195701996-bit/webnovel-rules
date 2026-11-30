"""Only an explicit chapter load may request a manifest inside the Android reader."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
MANGA = (ROOT / "android/app/src/main/java/com/webnovel/mobile/MangaScreens.kt").read_text(encoding="utf-8")


def test_reader_requests_manifests_only_when_entering_or_retrying_a_chapter():
    reader = MANGA.split("fun MangaReaderScreen(", 1)[1]
    load = re.search(r"^    suspend fun loadChapter\(.*?^    }", reader, re.M | re.S)
    assert load, "the reader needs an explicit chapter-loading path"
    assert "readerChapterUrls(d.source, d.comicId, ch.id, localCatalog)" in load[0]
    outside_load = reader[:load.start()] + reader[load.end():]
    assert "readerChapterUrls(" not in outside_load, "approaching the tail must not load another manifest"
    assert not re.search(r'"[^"\n]*/(?:urls|images)\b', outside_load), \
        "a background effect must not bypass the manifest request policy"
