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


def catalog_rows(rows):
    works = {}
    for row in rows:
        classes = set(row["分類番号"].split())
        if classes.isdisjoint({"913", "K913"}) or row["作品著作権フラグ"] != "なし":
            continue
        card, article = (row[key].removeprefix(SITE) for key in ("図書カードURL", "XHTML/HTMLファイルURL"))
        if not (re.fullmatch(r"/cards/[0-9]+/card[0-9]+\.html", card)
                and re.fullmatch(r"/cards/[0-9]+/files/[\w.-]+\.html?", article)):
            continue
        if card not in works:
            works[card] = dict(title=row["作品名"], subtitle=row["副題"], reading=row["作品名読み"],
                               authors=[], translators=[], card=card, article=article,
                               updated=row["XHTML/HTMLファイル最終更新日"])
        if "K913" in classes:
            works[card]["children"] = True
        role = {"著者": "authors", "翻訳者": "translators"}.get(row["役割フラグ"])
        name = " ".join(filter(None, (row["姓"], row["名"])))
        if role and name and name not in works[card][role]:
            works[card][role].append(name)
    return sorted(works.values(), key=lambda w: (w["reading"], w["card"]))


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
