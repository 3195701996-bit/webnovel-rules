"""Read and write a personal OPML subscription outline, preserving folder paths."""
import json
from lxml import etree

from engine.rss import subscription_url

MAX_BYTES = 1024 * 1024
MAX_OUTLINES = 1000
MAX_DEPTH = 12


def _label(value):
    if not isinstance(value, str) or len(value) > 500 or any(ord(c) < 32 for c in value):
        raise ValueError("订阅或分组名称无效")
    return value.strip()


def locations(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_OUTLINES:
        raise ValueError("请选择要保留的分组")
    result = {}
    for item in raw:
        if not isinstance(item, dict) or not isinstance(path := item.get("folders"), list) or len(path) > MAX_DEPTH:
            raise ValueError("分组路径无效")
        folder = tuple(_label(p) for p in path)
        if not all(folder):
            raise ValueError("分组名称为空")
        result.setdefault(folder, _label(item.get("title", "")))
    return [{"title": title, "folders": list(folder)} for folder, title in result.items()]


def parse(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("请选择 1 MiB 以内的 OPML 文件")
    try:
        root = etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
    except etree.XMLSyntaxError:
        raise ValueError("无法读取 OPML 文件") from None
    if root.tag != "opml" or root.getroottree().docinfo.doctype or (body := root.find("body")) is None:
        raise ValueError("文件需要包含 OPML 订阅目录")
    feeds, invalid = {}, []
    count = duplicates = 0

    def visit(parent, folder):
        nonlocal count, duplicates
        for line in parent.iterchildren("outline"):
            count += 1
            if count > MAX_OUTLINES or len(folder) > MAX_DEPTH:
                raise ValueError("订阅清单超过 1000 项或分组超过 12 层")
            title = _label(line.get("text") or line.get("title") or "")
            if "xmlUrl" in line.attrib:
                try:
                    url = subscription_url(line.get("xmlUrl"))
                except ValueError as exc:
                    invalid.append(dict(title=title, folders=folder, error=str(exc)))
                    continue
                if url in feeds:
                    duplicates += 1
                paths = feeds.setdefault(url, {})
                paths.setdefault(folder, title)
            elif len(line):
                if not title:
                    raise ValueError("文件夹需要名称")
                visit(line, (*folder, title))
    visit(body, ())
    return dict(items=[dict(url=url, title=next(iter(paths.values())) or url,
                            locations=[dict(folders=list(f), title=t) for f, t in paths.items()])
                       for url, paths in feeds.items()], invalid=invalid, duplicates=duplicates)


def export(rows):
    root = etree.Element("opml", version="2.0")
    etree.SubElement(etree.SubElement(root, "head"), "title").text = "我的订阅"
    folders = {(): etree.SubElement(root, "body")}
    for row in rows:
        path = tuple(json.loads(row["folder"])) if row["folder"] else ()
        for depth in range(1, len(path) + 1):
            key = path[:depth]
            if key not in folders:
                folders[key] = etree.SubElement(folders[key[:-1]], "outline", text=key[-1])
        title = row["alias"] or row["title"] or row["url"]
        etree.SubElement(folders[path], "outline", type="rss", text=title, title=title, xmlUrl=row["url"])
    out = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    if len(out) > MAX_BYTES:
        raise ValueError("当前订阅清单超过 1 MiB 导出上限")
    return out
