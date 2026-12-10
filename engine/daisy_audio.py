"""Build a local DAISY 2.02 navigation and clip timeline from its original ZIP."""

import posixpath
import wave
import zlib
from bisect import bisect_right
from collections import Counter, defaultdict
from zipfile import BadZipFile, ZipFile

from .audiobook_media import MAX_CHAPTERS, mp3
from .epub_import import _link, _name, _xml
from .epub_narration import clock

MIMES = {".mp3": "audio/mpeg", ".wav": "audio/wav"}
MAX_CONTAINER_BYTES = 2 << 30


def _smil(archive, path):
    root = _xml(archive, path)
    body = root.find("{*}body")
    if _name(root) != "smil" or body is None:
        raise ValueError("缺少 SMIL 播放顺序")
    clips, anchors = [], {"": 0}
    for node in body.iter():
        ident = node.get("id")
        if ident:
            anchors[ident] = None if ident in anchors else len(clips)
        if _name(node) == "audio":
            clips.append(node)
    return clips, anchors


def _track_length(archive, path, mime):
    info = archive.getinfo(path)
    with archive.open(info) as stream:
        if mime == "audio/mpeg":
            return mp3(stream, info.file_size)[1]
        with wave.open(stream, "rb") as wav:
            rate = wav.getframerate()
            if rate <= 0:
                raise ValueError("录音采样率无效")
            return round(wav.getnframes() * 1000 / rate)


def _time_ms(value):
    return round(clock(value.removeprefix("npt=")) * 1000)


def inspect(path):
    try:
        with ZipFile(path) as archive:
            return _inspect(archive)
    except OverflowError as exc:
        raise ValueError("DAISY 播放索引过大") from exc
    except (BadZipFile, NotImplementedError, EOFError, zlib.error) as exc:
        raise ValueError("无法读取 DAISY ZIP") from exc


def _inspect(archive):
    members = archive.infolist()
    if len(members) > 32000 or sum(i.file_size for i in members) > MAX_CONTAINER_BYTES:
        raise ValueError("DAISY 书包展开后超过上限")
    names = Counter(i.filename for i in members)
    indexes = [name for name in names if posixpath.basename(name).lower() == "ncc.html"]
    if len(indexes) != 1 or any(n != 1 for n in names.values()):
        raise ValueError("DAISY 书包需要唯一的 ncc.html 和无重名资源")
    if any(i.flag_bits & 1 for i in members):
        raise ValueError("此 DAISY 书包包含加密资源")
    index = indexes[0]
    doc = _xml(archive, index, html=True)
    metadata = {
        (n.get("name") or "").lower(): (n.get("content") or "").strip()
        for n in doc.iter()
        if _name(n) == "meta"
    }
    if (
        metadata.get("dc:format", metadata.get("ncc:format", "")).lower()
        != "daisy 2.02"
    ):
        raise ValueError("需要 DAISY 2.02 格式标记")
    title = metadata.get("dc:title") or next(
        (" ".join(n.itertext()).strip() for n in doc.iter() if _name(n) == "title"), ""
    )
    nodes, docs, targets = [], {}, defaultdict(set)
    parents = []
    smil_bytes = 0
    for heading in doc.iter():
        tag = _name(heading)
        if tag not in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            continue
        node = {
            "title": " ".join("".join(heading.itertext()).split())[:512]
            or "未命名小节",
            "level": int(tag[1]),
            "id": len(nodes),
        }
        while parents and parents[-1]["level"] >= node["level"]:
            parents.pop()
        node["breadcrumb"] = " / ".join(h["title"] for h in [*parents, node])
        parents.append(node)
        nodes.append(node)
        if len(nodes) > MAX_CHAPTERS:
            raise ValueError("DAISY 目录项过多")
        anchor = next((n for n in heading.iter() if _name(n) == "a"), None)
        try:
            ref = anchor.get("href") if anchor is not None else None
            source, fragment = _link(index, ref or "")
            if not ref or source not in names or not source.lower().endswith(".smil"):
                raise ValueError("缺少书包内的 SMIL")
            if source not in docs:
                smil_bytes += archive.getinfo(source).file_size
                if smil_bytes > 32 << 20:
                    raise OverflowError("DAISY 播放索引过大")
                try:
                    docs[source] = _smil(archive, source)
                except (ValueError, BadZipFile, NotImplementedError, EOFError, zlib.error):
                    docs[source] = None
            if docs[source] is None:
                raise ValueError("小节的 SMIL 播放索引损坏或无法读取")
            clips, anchors = docs[source]
            at = anchors.get(fragment)
            if at is None or at >= len(clips):
                raise ValueError("找不到小节的录音起点")
            node["target"] = (source, at)
            targets[source].add(at)
        except ValueError as exc:
            node["error"] = str(exc)
    boundaries = {
        source: sorted(points) + [len(docs[source][0])]
        for source, points in targets.items()
    }
    tracks, segments, chapters, starts = {}, [], [], {}
    elapsed = 0
    for node in nodes:
        target = node.pop("target", None)
        if target is None:
            continue
        if target in starts:
            node["start_ms"] = starts[target]
            continue
        source, at = target
        stop = boundaries[source][bisect_right(boundaries[source], at)]
        section = []
        try:
            for audio in docs[source][0][at:stop]:
                member, fragment = _link(source, audio.get("src", ""))
                mime = MIMES.get(posixpath.splitext(member or "")[1].lower())
                if member not in names or not mime or fragment:
                    raise ValueError("录音不在书包内或格式暂不支持")
                if member not in tracks:
                    tracks[member] = {
                        "path": member,
                        "type": mime,
                        "id": len(tracks),
                        "duration_ms": _track_length(archive, member, mime),
                    }
                track = tracks[member]
                begin = _time_ms(audio.get("clip-begin", "0"))
                end = (
                    _time_ms(audio.get("clip-end"))
                    if "clip-end" in audio.attrib
                    else track["duration_ms"]
                )
                if not 0 <= begin < end <= track["duration_ms"]:
                    raise ValueError("录音时间超出本音轨")
                section.append({"track": track["id"], "begin_ms": begin, "end_ms": end})
        except (ValueError, wave.Error, EOFError, BadZipFile, NotImplementedError, zlib.error) as exc:
            node["error"] = str(exc) or "录音片段损坏"
            continue
        starts[target] = node["start_ms"] = elapsed
        for clip in section:
            segments.append({**clip, "start_ms": elapsed})
            elapsed += clip["end_ms"] - clip["begin_ms"]
        chapters.append(
            {"title": node["title"], "start_ms": node["start_ms"], "end_ms": elapsed}
        )
    if not segments:
        raise ValueError("DAISY 目录没有可播放的录音片段")
    return {
        "title": title[:512],
        "duration_ms": elapsed,
        "chapters": chapters,
        "navigation": nodes,
        "tracks": list(tracks.values()),
        "segments": segments,
    }
