"""The same local, metadata-bearing CBZ offered by the comic detail page."""
from hashlib import sha256
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from flask import make_response

from server import manga_comicinfo


def edition(options, preview, limit):
    with make_response(manga_comicinfo.export_comicinfo(options["source"], options["comic_id"])) as response:
        if response.status_code != 200:
            raise ValueError((response.get_json(silent=True) or {}).get("error") or "本地漫画导出失败")
        if response.content_length is None or response.content_length > limit:
            raise ValueError("附件超过 20 MiB，请返回导出页选择单章")
        response.direct_passthrough = False
        raw = response.get_data()
    # ZIP timestamps change between exports. Bind the confirmation to the actual
    # ordered member names and contents, including ComicInfo and the page images.
    digest = sha256()
    with ZipFile(BytesIO(raw)) as archive:
        members = archive.infolist()
        for item in members:
            digest.update(sha256(item.filename.encode()).digest())
            member = sha256()
            with archive.open(item) as stream:
                while chunk := stream.read(65536):
                    member.update(chunk)
            digest.update(member.digest())
        info = ElementTree.fromstring(archive.read("ComicInfo.xml"))
    title = info.findtext("Title") or info.findtext("Series") or options["comic_id"]
    count = int(info.findtext("PageCount") or 0)
    if not count:
        raise ValueError("没有可发送的本地漫画页")
    return None if preview else BytesIO(raw), dict(revision=digest.hexdigest(), exported_count=count), title
