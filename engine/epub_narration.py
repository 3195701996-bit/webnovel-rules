"""Read SMIL timing against the actual rendered text of a retained EPUB."""

import bisect
import re
from collections import Counter
from decimal import Decimal

from lxml import html

from . import epub_import as epub
from . import publisher_layout as layout

AUDIO = {
    "audio/mpeg",
    "audio/mp4",
    "audio/aac",
    "audio/ogg",
    "audio/opus",
    "audio/wav",
    "audio/x-wav",
    "audio/flac",
    "audio/webm",
}
_SMIL = "application/smil+xml"


def clock(value):
    """EPUB media-overlay clock values in seconds, including partial and full clocks."""
    value = value.strip()
    count = re.fullmatch(r"([0-9]{1,12}(?:\.[0-9]{1,12})?)(h|min|ms|s)?", value)
    if count:
        factor = {"h": 3600, "min": 60, "ms": Decimal(".001")}.get(count[2], 1)
        return float(Decimal(count[1]) * factor)
    parts = re.fullmatch(
        r"(?:([0-9]{1,8}):)?([0-5][0-9]):([0-5][0-9](?:\.[0-9]{1,12})?)", value
    )
    if not parts:
        raise ValueError("旁白时间标记无效")
    return float(int(parts[1] or 0) * 3600 + int(parts[2]) * 60 + Decimal(parts[3]))


def tracks(digest, types):
    return {
        layout._id("m", digest + "/" + path): path
        for path, kind in types.items()
        if kind in AUDIO
    }


def _overlay(archive, member, types):
    _, root, manifest = epub._package(archive)
    nodes = root.findall("./{*}manifest/{*}item")
    refs = [
        n.get("media-overlay")
        for n in nodes
        if n.get("id") in manifest and manifest[n.get("id")][0] == member
    ]
    if not any(refs):
        return None
    if (
        len(refs) != 1
        or refs[0] not in manifest
        or sum(n.get("id") == refs[0] for n in nodes) != 1
    ):
        raise ValueError("本章的旁白清单缺失或重名")
    path, kind, _ = manifest[refs[0]]
    if kind != _SMIL or types.get(path) != _SMIL:
        raise ValueError("旁白时间表无法读取")
    root = epub._xml(archive, path)
    if epub._name(root) != "smil" or root.find("{*}body") is None:
        raise ValueError("旁白时间表缺少播放顺序")
    return path, root.find("{*}body")


def _clip(par, smil, member, elements, files):
    text = par.findall("{*}text")
    audio = par.findall("{*}audio")
    if len(text) != 1 or len(audio) != 1:
        raise ValueError
    source, fragment = epub._link(smil, text[0].get("src") or "")
    path, audio_fragment = epub._link(smil, audio[0].get("src") or "")
    target = layout.anchor_id(fragment)
    if (
        source != member
        or target not in elements
        or path not in files
        or audio_fragment
    ):
        raise ValueError
    begin = clock(audio[0].get("clipBegin", "0"))
    end = clock(audio[0].get("clipEnd")) if "clipEnd" in audio[0].attrib else None
    if end is not None and end <= begin:
        raise ValueError
    el = elements[target]
    label = (
        " ".join(el.text_content().split())[:240]
        or el.get("aria-label")
        or el.get("alt")
        or ""
    )
    return target, label, files[path], begin, end


def timeline(directory, saved, document):
    with layout.open_publication(directory, saved) as (
        archive,
        digest,
        types,
        docs,
        chapters,
    ):
        member = docs.get(document)
        if member is None:
            raise ValueError("所选文档与原书版本不一致")
        result = {
            "document": document,
            "edition": digest,
            "cues": [],
            "skipped": 0,
            "previous_chapter_url": None,
            "next_chapter_url": None,
        }
        if types[member] not in layout._HTML:
            return result
        overlay = _overlay(archive, member, types)
        if overlay is None:
            return result
        smil, body = overlay
        markup, _, _, positions = layout._render(
            archive,
            member,
            digest,
            types,
            docs,
            chapters.encrypted,
            directory,
            structure_only=True,
        )
        tree = html.fromstring(markup)
        elements = {el.get("id"): el for el in tree.iter() if el.get("id")}
        elements[""] = tree
        versions = Counter(
            ch.get("url") for ch in saved.get("chapters", ()) if isinstance(ch, dict)
        )

        def chapter_url(index):
            url = f"urn:webnovel:local:{digest}:{index + 1}"
            return url if versions[url] == 1 else None

        rows = chapters.through(archive, member=member)
        indices = [i for i, row in enumerate(rows) if row[0] == member]
        boundaries = sorted(
            (positions.get(rows[i][1], -1), i)
            for i in indices
            if not rows[i][1] or rows[i][1] in positions
        )
        if indices:
            result["next_chapter_url"] = chapter_url(indices[-1] + 1)
            result["previous_chapter_url"] = chapter_url(indices[0] - 1)
        members = {item.filename: item for item in archive.infolist()}
        files = {
            path: tid
            for tid, path in tracks(digest, types).items()
            if path in members
            and not members[path].flag_bits & 1
            and members[path].file_size > 0
        }
        for ordinal, par in enumerate(body.iterfind(".//{*}par")):
            try:
                target, label, track, begin, end = _clip(
                    par, smil, member, elements, files
                )
            except ValueError:
                result["skipped"] += 1
                continue
            pos = (
                bisect.bisect_right(boundaries, (positions.get(target, -1), len(rows)))
                - 1
            )
            idx = boundaries[pos][1] if pos >= 0 else indices[0] if indices else None
            result["cues"].append(
                {
                    "id": layout._id("c", f"{digest}/{smil}/{ordinal}"),
                    "anchor": target,
                    "text": label,
                    "track": track,
                    "begin": begin,
                    "end": end,
                    "chapter_url": chapter_url(idx) if idx is not None else None,
                }
            )
        return result
