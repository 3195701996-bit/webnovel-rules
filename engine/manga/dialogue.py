"""Group OCR lines into local dialogue regions without changing the page image."""

import csv
import io
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time

from PIL import Image, ImageStat, ImageOps, ImageFilter

MAX_BYTES = 4 << 20
MAX_SIDE = 2048
_gate = threading.BoundedSemaphore(2)
LANG = {"en": "eng", "zh": "chi_sim", "zh-vert": "chi_sim", "zh-Hant": "chi_tra", "ja": "jpn"}


class Unavailable(Exception):
    pass


def page_image(data):
    with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as src:
        if max(src.size) > MAX_SIDE or getattr(src, "is_animated", False):
            raise ValueError("请选择长边不超过 2048 像素的当前页")
        return ImageOps.exif_transpose(src).convert("RGB")


def _line_order(lines, rtl):
    # Sort within horizontal bands; anchor each band to its first top edge.
    remaining = sorted(lines, key=lambda b: b[1])
    while remaining:
        first = remaining[0]
        cutoff = first[1] + (first[3] - first[1]) * 0.65
        band = [b for b in remaining if b[1] <= cutoff]
        yield from sorted(band, key=lambda b: -b[2] if rtl else b[0])
        remaining = remaining[len(band) :]


def _group_lines(gray, lines):
    groups = []
    for x, y, r, b, text in sorted(lines, key=lambda row: row[1]):
        if not text.strip() or not (
            0 <= x < r <= gray.width and 0 <= y < b <= gray.height
        ):
            continue
        # Ignore lettering inferred from heavily textured, dark artwork. A light
        # balloon may itself be translucent, so don't require pure white pixels.
        patch = gray.crop((x, y, r, b))
        if ImageStat.Stat(patch).median[0] < 139:
            continue
        line = [x, y, r, b, text.strip()]
        near = []
        for group in groups:
            left, top, right, bottom, previous = group[-1]
            height = max(b - y, bottom - top)
            overlap = min(right, r) - max(left, x)
            if (
                overlap >= 0.35 * min(right - left, r - x)
                and -0.3 * height <= y - bottom <= 0.95 * height
                and max(bottom - top, b - y) < 2.4 * min(bottom - top, b - y)
            ):
                near.append((abs(y - bottom) + 0.2 * abs(x + r - left - right), group))
        if near:
            min(near, key=lambda pair: pair[0])[1].append(line)
        else:
            groups.append([line])
    boxes = []
    for group in groups:
        text = " ".join(line[4] for line in group)
        text = re.sub(
            r"(?<=[\u3040-\u30ff\u3400-\u9fff]) +(?=[\u3040-\u30ff\u3400-\u9fff])",
            "",
            text,
        )
        if len(text) > 1400 or sum(c.isalnum() for c in text) < 2:
            continue
        boxes.append(
            (
                min(l[0] for l in group),
                min(l[1] for l in group),
                max(l[2] for l in group),
                max(l[3] for l in group),
                text,
            )
        )
    return boxes


def regions(image, lines, direction, *, columns=False):
    if direction not in ("ltr", "rtl"):
        raise ValueError("阅读方向无效")
    if not lines:
        return []
    gray = image.convert("L")
    from engine.manga import guided_panels

    panel_image = gray.copy()
    panel_image.thumbnail((960, 960))
    encoded = io.BytesIO()
    panel_image.save(encoded, "PNG")
    panels = guided_panels.detect(encoded.getvalue(), direction)
    within = [[] for _ in range(len(panels) + 1)]
    for box in lines:
        cx, cy = (
            (box[0] + box[2]) / (2 * image.width),
            (box[1] + box[3]) / (2 * image.height),
        )
        idx = next(
            (
                i
                for i, p in enumerate(panels)
                if p["x"] <= cx <= p["x"] + p["w"] and p["y"] <= cy <= p["y"] + p["h"]
            ),
            len(panels),
        )
        within[idx].append(box)
    ordered = []
    for band in within:
        # A restored upright column already owns its balloon rectangle. Joining two
        # nearby columns vertically could erase artwork between different balloons.
        grouped = ([box for col in band for box in _group_lines(gray, [col])]
                   if columns else _group_lines(gray, band))
        ordered.extend(_line_order(grouped, direction == "rtl"))
    return [
        dict(
            x=x / image.width,
            y=y / image.height,
            w=(r - x) / image.width,
            h=(b - y) / image.height,
            text=text,
        )
        for x, y, r, b, text in ordered
    ][:100]


def mobile_groups(data, lines_json, direction, columns=""):
    lines = json.loads(lines_json)
    if columns:
        from engine.manga.vertical_dialogue import restore
        lines = restore(lines, json.loads(columns))
    return json.dumps(
        regions(page_image(bytes(data)), lines, direction, columns=bool(columns)),
        ensure_ascii=False,
    )


def _read_lines(tsv):
    rows = {}
    for word in csv.DictReader(
        io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        text = (word["text"] or "").strip()
        if word["level"] != "5" or not text:
            continue
        x, y, w, h = (int(word[k]) for k in ("left", "top", "width", "height"))
        key = tuple(word[k] for k in ("block_num", "par_num", "line_num"))
        rows.setdefault(key, []).append((x, y, x + w, y + h, text, float(word["conf"])))
    lines = []
    for words in rows.values():
        weight = sum(len(w[4]) for w in words)
        score = sum(w[5] * len(w[4]) for w in words) / weight
        if not math.isfinite(score):
            continue
        lines.append(
            [
                min(w[0] for w in words),
                min(w[1] for w in words),
                max(w[2] for w in words),
                max(w[3] for w in words),
                " ".join(w[4] for w in words),
                score,
            ]
        )
    return lines


def recognize(data, language, direction):
    if language not in LANG or direction not in ("ltr", "rtl"):
        raise ValueError("语言或阅读方向无效")
    try:
        image = page_image(data)
    except (Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("图像超限或无法解码") from exc
    executable = shutil.which("tesseract")
    if not executable:
        raise Unavailable("此引擎未安装 Tesseract，可继续整页阅读")
    if not _gate.acquire(blocking=False):
        raise Unavailable("文字识别正在使用，请稍后重试")
    try:
        gray = image.convert("L")
        histogram = gray.histogram()
        # On flat dark panels the silhouette of a white balloon can be mistaken
        # for a giant glyph. Remove the flat surround on the recognition copy.
        candidate = image
        dominant = max(range(139), key=histogram.__getitem__)
        if histogram[dominant] > 0.22 * gray.width * gray.height:
            if dominant > 40:
                # Preserve wide ink strokes (notably CJK) inside white balloons.
                candidate = gray.point(lambda v: 255 if abs(v - dominant) < 10 else v)
            else:
                light = gray.filter(
                    ImageFilter.BoxBlur(max(4, min(gray.size) // 60))
                ).point(lambda v: 255 if v > 150 else 0)
                candidate = Image.composite(gray, Image.new("L", gray.size, 255), light)
        deadline = time.monotonic() + 16

        def read_region(crop, mode):
            payload = io.BytesIO()
            crop.save(payload, "PNG")
            result = subprocess.run(
                [
                    executable,
                    "stdin",
                    "stdout",
                    "-l",
                    LANG[language],
                    "--psm",
                    mode,
                    "tsv",
                ],
                input=payload.getvalue(),
                capture_output=True,
                timeout=max(0.1, deadline - time.monotonic()),
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            )
            if result.returncode:
                raise Unavailable("识别失败，请检查 Tesseract 是否安装了所选语言包")
            return _read_lines(result.stdout.decode("utf-8"))

        if language == "zh-vert":
            from engine.manga import vertical_dialogue
            strip, mapping = vertical_dialogue.sheet(image)
            if not mapping:
                return []
            rows = [row[:5] for row in read_region(strip, "6") if row[5] >= 45]
            return regions(image, vertical_dialogue.restore(rows, mapping), direction, columns=True)

        rows = read_region(candidate, "11")
        good = [row[:5] for row in rows if row[5] >= 58]
        # Re-read doubtful lettering adjoining a confident line, in a small
        # image of just that area. Keep only newly verified high-confidence lines.
        tries = 0
        for x, y, r, b, txt, score in rows:
            if tries >= 4 or time.monotonic() + 0.5 >= deadline:
                break
            if score >= 58 or sum(ch.isalpha() for ch in txt) < 3:
                continue
            if not any(
                min(r, c) > max(x, a) and -0.65 * (b - y) < y - d < (b - y) * 0.85
                for a, _, c, d, _ in good
            ):
                continue
            left, top = max(0, x - 2), max(0, y - 2)
            crop = candidate.crop(
                (left, top, min(image.width, r + 2), min(image.height, b + 2))
            )
            tries += 1
            for a, v, c, d, text, confidence in read_region(crop, "6"):
                if confidence < 82 or sum(ch.isalnum() for ch in text) < 2:
                    continue
                line = [left + a, top + v, left + c, top + d, text]
                if not any(
                    min(line[2], k[2]) > max(line[0], k[0])
                    and min(line[3], k[3]) - max(line[1], k[1])
                    > 0.55 * min(d - v, k[3] - k[1])
                    for k in good
                ):
                    good.append(line)
        return regions(image, good, direction)
    except subprocess.TimeoutExpired as exc:
        raise Unavailable("本页识别超时，可返回原图") from exc
    finally:
        _gate.release()
