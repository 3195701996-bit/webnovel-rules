"""Read timing and chapter metadata from a local file, without decoding or resolving URLs."""

import struct
from bisect import bisect_right

BAD_MP3 = "MP3 帧不完整或编码不受支持"
BAD_MP4 = "M4B 的音轨、章标或时间表不完整"
MAX_INDEX = 64 << 20
MAX_CHAPTERS = 12000


def require(condition, message=BAD_MP4):
    if not condition:
        raise ValueError(message)


def syncsafe(data):
    require(len(data) == 4 and all(b < 128 for b in data), BAD_MP3)
    return sum(b << shift for b, shift in zip(data, (21, 14, 7, 0)))


def mp3_title(tag, version, flags):
    # The audio starts after the complete tag even when its optional metadata is unfamiliar.
    if version not in (2, 3, 4) or flags & 0xC0:
        return ""
    i = 0
    while i + 10 < len(tag):
        n = 3 if version == 2 else 4
        frame = tag[i : i + n]
        raw = tag[i + n : i + 2 * n]
        size = syncsafe(raw) if version == 4 else int.from_bytes(raw, "big")
        i += 6 if version == 2 else 10
        if not size or size > len(tag) - i:
            break
        if frame in (b"TIT2", b"TT2"):
            names = ("latin1", "utf-16", "utf-16be", "utf-8")
            if tag[i] < len(names):
                try:
                    return (
                        tag[i + 1 : i + size].decode(names[tag[i]]).strip("\x00 ")[:512]
                    )
                except UnicodeError:
                    return ""
        i += size
    return ""


def mp3(stream, size):
    head = stream.read(10)
    title = ""
    if head[:3] == b"ID3" and len(head) == 10:
        length = syncsafe(head[6:10])
        require(length <= min(size - 10, MAX_INDEX), BAD_MP3)
        title = mp3_title(stream.read(length), head[3], head[5])
        if head[3] == 4 and head[5] & 16:
            stream.seek(10, 1)
    else:
        stream.seek(0)
    rates = (
        (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
        (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    )
    samples, count, frequency = 0, 0, 0
    while stream.tell() < size:
        pos = stream.tell()
        h = stream.read(4)
        if count and h.startswith(b"TAG") and size - pos == 128:
            if not title:
                stream.seek(pos + 3)
                title = stream.read(30).decode("latin1").strip("\x00 ")
            break
        if count and h == b"APET" and stream.read(4) == b"AGEX":
            break
        if (
            count
            and h.strip(b"\0") == b""
            and size - pos <= 8192
            and not stream.read().strip(b"\0")
        ):
            break
        require(
            len(h) == 4 and h[0] == 255 and h[1] & 224 == 224 and h[1] & 6 == 2, BAD_MP3
        )
        version, rate, freq = h[1] >> 3 & 3, h[2] >> 4, h[2] >> 2 & 3
        require(version != 1 and 0 < rate < 15 and freq < 3, BAD_MP3)
        hz = (44100, 48000, 32000)[freq] // {3: 1, 2: 2, 0: 4}[version]
        require(frequency in (0, hz), BAD_MP3)
        frequency = hz
        frame = (144000 if version == 3 else 72000) * rates[version == 3][
            rate
        ] // hz + (h[2] >> 1 & 1)
        require(pos + frame <= size, BAD_MP3)
        stream.seek(pos + frame)
        samples += 1152 if version == 3 else 576
        count += 1
    require(count >= 2, BAD_MP3)
    return title, round(samples * 1000 / frequency), []


def boxes(buf):
    pos = 0
    while pos < len(buf):
        require(len(buf) - pos >= 8)
        size, name = struct.unpack_from(">I4s", buf, pos)
        start = pos + 8
        if size == 1:
            (size,) = struct.unpack_from(">Q", buf, start)
            start += 8
        end = pos + size if size else len(buf)
        require(start <= end <= len(buf))
        yield name, buf[start:end]
        pos = end


def child(buf, *path):
    for name in path:
        buf = next((d for t, d in boxes(buf) if t == name), memoryview(b""))
    return buf


def integer(d, pos, n=4):
    require(0 <= pos <= len(d) - n)
    return int.from_bytes(d[pos : pos + n], "big")


def clock(d):
    require(len(d) >= 20 and d[0] in (0, 1))
    offset = 20 if d[0] else 12
    scale = integer(d, offset)
    require(scale)
    return scale, integer(d, offset + 4, 8 if d[0] else 4)


def table(d, fmt):
    count = integer(d, 4)
    require(len(d) - 8 == count * struct.calcsize(fmt))
    return struct.iter_unpack(fmt, d[8:])


def points(raw, duration):
    require(len(raw) <= MAX_CHAPTERS)
    out = []
    for start, title in raw:
        require(0 <= start < duration and (not out or out[-1]["start_ms"] < start))
        if out:
            out[-1]["end_ms"] = start
        out.append(
            {
                "start_ms": start,
                "end_ms": duration,
                "title": title or f"第 {len(out) + 1} 章",
            }
        )
    return out


def nero_chapters(d):
    require(len(d) > 4 and d[0] in (0, 1))
    pos = 8 if d[0] else 4
    count = integer(d, pos, 1)
    pos += 1
    raw = []
    for _ in range(count):
        ticks, length = struct.unpack_from(">QB", d, pos)
        pos += 9
        require(pos + length <= len(d))
        raw.append(
            (
                round(ticks / 10000),
                bytes(d[pos : pos + length]).decode("utf-8", "replace"),
            )
        )
        pos += length
    return raw


def sample_chunks(stbl, media_ranges):
    """Check each chunk's entire byte span before exposing its local sample offsets."""
    wide = child(stbl, b"co64")
    offsets = wide or child(stbl, b"stco")
    chunk_count = integer(offsets, 4)
    sizes = child(stbl, b"stsz")
    fixed, count = struct.unpack_from(">II", sizes, 4)
    require(0 < chunk_count <= count and len(sizes) == 12 + (0 if fixed else count * 4))
    layout = iter(table(child(stbl, b"stsc"), ">III"))
    current = next(layout, None)
    require(current and current[0] == 1)
    following = next(layout, None)
    starts = [a for a, _ in media_ranges]
    sample = 0
    for i, (offset,) in enumerate(table(offsets, ">Q" if wide else ">I"), 1):
        if following and following[0] == i:
            current, following = following, next(layout, None)
        _, per, description = current
        require(
            (not following or i < following[0] <= chunk_count)
            and 0 < per <= count - sample
            and description == 1
        )
        lengths = sizes[12 + 4 * sample : 12 + 4 * (sample + per)]
        span = (
            fixed * per
            if fixed
            else sum(n for (n,) in struct.iter_unpack(">I", lengths))
        )
        area = bisect_right(starts, offset) - 1
        require(span and area >= 0 and offset + span <= media_ranges[area][1])
        yield offset, per, fixed, lengths
        sample += per
    require(sample == count)


def quicktime_chapters(stream, track, movie_scale, media_ranges):
    media = child(track, b"mdia")
    scale, _ = clock(child(media, b"mdhd"))
    stbl = child(media, b"minf", b"stbl")
    stsz = child(stbl, b"stsz")
    fixed, count = struct.unpack_from(">II", stsz, 4)
    require(0 < count <= MAX_CHAPTERS and len(stsz) == 12 + (0 if fixed else 4 * count))
    edit = child(track, b"edts", b"elst")
    starts, ticks = [], 0
    for run, delta in table(child(stbl, b"stts"), ">II"):
        require(0 < run <= count - len(starts) and delta)
        for _ in range(run):
            starts.append(ticks)
            ticks += delta
    require(len(starts) == count)
    idx, raw = 0, []
    for offset, per, fixed, lengths in sample_chunks(stbl, media_ranges):
        for index in range(per):
            size = fixed or integer(lengths, 4 * index)
            require(size >= 2)
            stream.seek(offset)
            n = int.from_bytes(stream.read(2), "big")
            require(n <= size - 2)
            word = stream.read(n)
            encoding = (
                "utf-16" if word.startswith((b"\xfe\xff", b"\xff\xfe")) else "utf-8"
            )
            raw.append((starts[idx], word.decode(encoding, "replace")[:512]))
            idx += 1
            offset += size
    require(idx == count)
    if not edit:
        return [(round(t * 1000 / scale), title) for t, title in raw]
    # Empty edits delay presentation; a media edit may start inside an existing chapter.
    require(edit[0] in (0, 1) and integer(edit, 4) <= MAX_CHAPTERS)
    timeline, movie_time = [], 0
    for length, origin, rate in table(edit, ">QqI" if edit[0] else ">IiI"):
        require(rate == 65536 and origin >= -1)
        if origin >= 0 and length:
            idx = max(0, bisect_right(starts, origin) - 1)
            while (
                idx < len(raw) and (starts[idx] - origin) * movie_scale < length * scale
            ):
                at = round(
                    1000
                    * (movie_time / movie_scale + max(0, starts[idx] - origin) / scale)
                )
                timeline.append((at, raw[idx][1]))
                require(len(timeline) <= MAX_CHAPTERS)
                idx += 1
        movie_time += length
    return timeline


def m4b(stream, size):
    moov, ranges = None, []
    atom_count = 0
    while stream.tell() < size:
        atom_count += 1
        require(atom_count <= 100000)
        pos = stream.tell()
        length, tag = struct.unpack(">I4s", stream.read(8))
        if length == 1:
            (length,) = struct.unpack(">Q", stream.read(8))
        end = pos + length if length else size
        start = stream.tell()
        require(start <= end <= size)
        if tag == b"moov":
            require(moov is None and end - start <= MAX_INDEX)
            moov = memoryview(stream.read(end - start))
        elif tag == b"mdat":
            ranges.append((start, end))
        stream.seek(end)
    require(moov and ranges)
    require(not child(moov, b"rmra"), "仅支持内含本地音轨的 M4B")
    movie_scale, length = clock(child(moov, b"mvhd"))
    duration = round(1000 * length / movie_scale)
    require(0 < duration < 2**53)
    tracks, chapter_ids, audio = {}, [], False
    for tag, track in boxes(moov):
        if tag != b"trak":
            continue
        header = child(track, b"tkhd")
        ident = integer(header, 20 if header[0] else 12)
        tracks[ident] = track
        media = child(track, b"mdia")
        info = child(media, b"minf")
        refs = child(info, b"dinf", b"dref")
        require(
            refs
            and integer(refs, 4) >= 1
            and len(refs) >= 20
            and all(t == b"url " and integer(d, 0) & 1 for t, d in boxes(refs[8:])),
            "仅支持内含本地音轨的 M4B",
        )
        if bytes(child(media, b"hdlr")[8:12]) != b"soun":
            continue
        stbl = child(info, b"stbl")
        codec = child(stbl, b"stsd")[12:16]
        require(
            bytes(codec) in {b"mp4a", b"alac", b".mp3", b"Opus"},
            "不支持此 M4B 音频编码",
        )
        for _chunk in sample_chunks(stbl, ranges):
            pass
        audio = True
        ids = child(track, b"tref", b"chap")
        chapter_ids.extend(n for (n,) in struct.iter_unpack(">I", ids))
    require(audio, "文件没有可播放的 M4B 音轨")
    udta = child(moov, b"udta")
    meta = child(udta, b"meta")
    name = child(meta[4:], b"ilst", b"\xa9nam", b"data")
    title = bytes(name[8:2056]).decode("utf-8", "replace").strip()
    for ident in chapter_ids:
        track = tracks.get(ident)
        if track and bytes(child(track, b"mdia", b"hdlr")[8:12]) in (
            b"text",
            b"sbtl",
            b"subt",
        ):
            return (
                title,
                duration,
                points(
                    quicktime_chapters(stream, track, movie_scale, ranges), duration
                ),
            )
    chpl = child(udta, b"chpl")
    return title, duration, points(nero_chapters(chpl), duration) if chpl else []


def inspect(path, fmt):
    try:
        with path.open("rb") as stream:
            title, duration, chapters = (mp3 if fmt == "mp3" else m4b)(
                stream, path.stat().st_size
            )
    except (struct.error, IndexError, OverflowError) as exc:
        raise ValueError(BAD_MP3 if fmt == "mp3" else BAD_MP4) from exc
    return title, duration, chapters
