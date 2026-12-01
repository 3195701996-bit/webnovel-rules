"""Resolve contiguous novel volumes from local TOC evidence, preserving display order."""

import re
from collections import Counter
from dataclasses import dataclass

from .epub_editions import digest
from .novel_annotations import edition_id

_NUM = r"[零〇一二两兩三四五六七八九十百千萬万廿卅\d]+"
_VOLUME = re.compile(
    rf"^(第\s*{_NUM}\s*[卷巻部册冊]|[卷巻]\s*{_NUM}|[上中下][卷巻册冊部]|(?:Vol(?:ume)?\.?|Book)\s*(?:\d+|[IVXLCDM]+))"
    r"(?=$|[\s:：·、.—-]|第)",
    re.IGNORECASE,
)
_CHAPTER = re.compile(
    rf"(?:第\s*{_NUM}\s*[章回节節话話]|Chapter\s+[\d]+)", re.IGNORECASE
)


def volume_heading(name):
    match = _VOLUME.match(name)
    if not match:
        return None
    chapter = _CHAPTER.search(name, match.end())
    label = name[: chapter.start()] if chapter else name
    return (
        match[1].casefold().replace(" ", ""),
        label.rstrip(" ·、:：—-"),
        bool(chapter),
    )


@dataclass
class Volume:
    key: str
    label: str
    start: int
    chapters: list

    def describe(self):
        return {
            "id": self.key,
            "label": self.label,
            "start": self.start,
            "chapters": [str(ch.get("name") or "未命名章节") for ch in self.chapters],
        }


def volume_catalog(book_key, state, recovered=None):
    edition = edition_id(book_key, state)
    scopes = []
    current = None
    occurrences = Counter()
    group_runs = Counter()
    for index, row in enumerate(state.get("chapters") or [], 1):
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("url"), str)
            or not row["url"]
        ):
            raise ValueError("目录存在无法定位的章节")
        url = row["url"]
        occurrences[url] += 1
        name = str(row.get("name") or "").strip()
        label, group_id = (
            (row.get("volume"), row.get("volume_id"))
            if row.get("volume")
            else (recovered or {}).get(url, ("", None))
        )
        if group_id is not None and not isinstance(group_id, (str, int)):
            raise ValueError("目录卷册标识无效")
        if label:
            if not isinstance(label, str):
                raise ValueError("目录卷名无效")
            marker = ("metadata", label, group_id)
            boundary = marker != current
        else:
            heading = volume_heading(name)
            if heading:
                number, label, combined = heading
                marker = ("heading", number, label)
                boundary = not combined or current is None or current[:2] != marker[:2]
                if not boundary:
                    # Repeated prefixes may omit the subtitle, e.g. "第一卷 第二章".
                    # Distinct named volumes may also reuse the same ordinal.
                    new_subtitle = _VOLUME.sub("", label, count=1).strip()
                    prior_subtitle = _VOLUME.sub("", current[2], count=1).strip()
                    boundary = bool(new_subtitle and prior_subtitle and new_subtitle != prior_subtitle)
                    if not boundary:
                        marker = current
            elif current and current[0] == "heading":
                marker = current
                boundary = False
            else:
                marker, label = ("flat",), "未分卷章节"
                boundary = marker != current
        if boundary:
            # A title/ordinal alone cannot distinguish two editions or two volumes
            # with the same name. Reordering different volumes keeps their IDs.
            if marker[0] == "metadata" and group_id not in (None, ""):
                group_runs[group_id] += 1
                identity = ["group", group_id, group_runs[group_id]]
            else:
                identity = ["chapter", url, occurrences[url]]
            key = digest(["novel-volume-v1", edition, identity])
            scopes.append(Volume(key, label, index, []))
        scopes[-1].chapters.append(row)
        current = marker
    if len(scopes) == 1 and current == ("flat",):
        scopes[0].label = "全书（目录未分卷）"
    revision = digest(
        [
            edition,
            [
                [s.key, s.label, [[r["url"], r.get("name")] for r in s.chapters]]
                for s in scopes
            ],
        ]
    )
    return scopes, revision
