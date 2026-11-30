"""Build the offline Japanese fiction index from Aozora Bunko's extended UTF-8 CSV ZIP.

Official index: https://www.aozora.gr.jp/index_pages/person_all.html
Usage: python tools/build_aozora_catalog.py list_person_all_extended_utf8.zip
The output contains bibliographic metadata only. Text is fetched when a work is opened.
"""
import argparse
import csv
import gzip
import io
import json
import re
from pathlib import Path
from zipfile import ZipFile

SITE = "https://www.aozora.gr.jp"
OUTPUT = Path(__file__).resolve().parents[1] / "engine/adapters/aozora_catalog.json.gz"

# Reviewed publication names in the official 初出 column (whitespace removed).
EARLY_READER_PUBLICATIONS = {
    "幼稚園と家庭毎日のお話", "幼年の友", "幼年倶楽部", "幼年クラブ", "幼年ブック",
    "キンダーブック", "キンダーブツク", "コドモノクニ", "子供之友",
    "小学一年生", "小学二年生", "セウガク一年生", "セウガク二年生",
    "たのしい一年生", "たのしい二年生", "コクミン一年生", "コクミン二年生",
}


def _early_reader_publication(citation):
    # A citation can list several publications, with volume numbers or a named
    # supplement inside the title quotes. Publisher and work names stay outside.
    for label in re.findall(r"[「『]([^「」『』]+)", citation):
        name = "".join(label.split())
        name = re.split(r"(?:第?\d+巻|臨時増刊|[一二三四五六七八九十]+月増刊)", name, maxsplit=1)[0]
        if name in EARLY_READER_PUBLICATIONS:
            return True
    return False


def catalog_rows(rows):
    works = {}
    children_cards = set()
    for row in rows:
        classes = set(row["分類番号"].split())
        card = row["図書カードURL"].removeprefix(SITE)
        # Apply evidence from any contributor row to the entire card.
        if any(code.startswith("K") for code in classes) or _early_reader_publication(row["初出"]):
            children_cards.add(card)
            continue
        if "913" not in classes or row["作品著作権フラグ"] != "なし":
            continue
        article = row["XHTML/HTMLファイルURL"].removeprefix(SITE)
        if not (re.fullmatch(r"/cards/[0-9]+/card[0-9]+\.html", card)
                and re.fullmatch(r"/cards/[0-9]+/files/[\w.-]+\.html?", article)):
            continue
        if card not in works:
            works[card] = dict(title=row["作品名"], subtitle=row["副題"], reading=row["作品名読み"],
                               authors=[], translators=[], card=card, article=article,
                               updated=row["XHTML/HTMLファイル最終更新日"])
        role = {"著者": "authors", "翻訳者": "translators"}.get(row["役割フラグ"])
        name = " ".join(filter(None, (row["姓"], row["名"])))
        if role and name and name not in works[card][role]:
            works[card][role].append(name)
    return sorted((w for card, w in works.items() if card not in children_cards),
                  key=lambda w: (w["reading"], w["card"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zipfile", type=Path)
    args = parser.parse_args()
    with ZipFile(args.zipfile) as archive, archive.open("list_person_all_extended_utf8.csv") as raw:
        works = catalog_rows(csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")))
    if not works:
        raise ValueError("书目中没有符合条件的作品")
    payload = json.dumps(works, ensure_ascii=False, separators=(",", ":")).encode()
    with OUTPUT.open("wb") as out, gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as zipped:
        zipped.write(payload)
    print(f"{len(works)} works, {OUTPUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
