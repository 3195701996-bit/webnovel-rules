"""Reflow upright CJK lettering on light balloons for horizontal local OCR."""
from collections import deque
from PIL import Image, ImageDraw, ImageOps


def _balloons(image):
    small = image.convert("L")
    small.thumbnail((320, 320))
    w, h = small.size
    pixels = bytearray(small.point(lambda v: int(v >= 184)).tobytes())
    for i, value in enumerate(pixels):
        if not value:
            continue
        pixels[i] = 0
        queue = deque([i])
        spans = {}
        count = 0
        while queue:
            pos = queue.popleft()
            x, y = pos % w, pos // w
            a, b = spans.get(y, (x, x))
            spans[y] = min(a, x), max(b, x)
            count += 1
            for other in (pos-1 if x else -1, pos+1 if x+1<w else -1, pos-w, pos+w):
                if 0 <= other < len(pixels) and pixels[other]:
                    pixels[other] = 0
                    queue.append(other)
        if count < 65 or len(spans) < 8:
            continue
        # Inset the scanline envelope so that the outline isn't treated as a glyph.
        mask = Image.new("L", (w, h))
        draw = ImageDraw.Draw(mask)
        for y, (a, b) in spans.items():
            if b-a > 4:
                draw.line((a+2, y, b-2, y), fill=255)
        box = mask.getbbox()
        if box:
            sx, sy = image.width/w, image.height/h
            area = tuple(round(v*s) for v, s in zip(box, (sx, sy, sx, sy)))
            crop = image.crop(area).convert("L")
            yield Image.composite(crop, Image.new("L", crop.size, 255),
                                  mask.crop(box).resize(crop.size, Image.Resampling.NEAREST)), area


def _runs(projection, gap):
    spans = []
    for x, marked in enumerate(projection):
        if marked:
            if spans and x - spans[-1][1] <= gap:
                spans[-1][1] = x + 1
            else:
                spans.append([x, x+1])
    return spans


def sheet(image):
    rows = []
    for crop, (left, top, _, _) in _balloons(image):
        ink = crop.point(lambda v: 255 if v < 126 else 0)
        # Character components can have a small white gap between radicals.
        for a, b in reversed(_runs(ink.getprojection()[0], max(2, min(8, crop.width//24)))):
            width = b - a
            if width < 6:
                continue
            band = ink.crop((a, 0, b, crop.height))
            glyphs = _runs(band.getprojection()[1], max(2, round(width*.14)))
            group = []
            for y, end in glyphs:
                if group and y-group[-1][1] > width*.85:
                    if len(group) >= 2:
                        rows.append((crop, left, top, a, b, group))
                    group = []
                if .25*width <= end-y <= 1.7*width:
                    group.append((y, end))
                else:
                    group = []
            if len(group) >= 2:
                rows.append((crop, left, top, a, b, group))
    strips, mapping = [], []
    for crop, left, top, a, b, glyphs in rows:
        for start in range(0, len(glyphs), 32):
            chars = glyphs[start:start+32]
            if len(strips) >= 32:
                break
            strip = Image.new("L", (len(chars)*48+16, 64), 255)
            for i, (y, end) in enumerate(chars):
                glyph = ImageOps.contain(crop.crop((a, y, b, end)), (43, 43))
                strip.paste(glyph, (8+48*i+(48-glyph.width)//2, (64-glyph.height)//2))
            strips.append(strip)
            mapping.append((left+a, top+chars[0][0], left+b, top+chars[-1][1]))
    output = Image.new("L", (max((s.width for s in strips), default=1), max(1, 64*len(strips))), 255)
    for i, strip in enumerate(strips):
        output.paste(strip, (0, i*64))
    return output, mapping


def restore(rows, mapping):
    words = [[] for _ in mapping]
    for x, y, r, b, text in rows:
        index = int((y+b)/128)
        if 0 <= index < len(mapping) and min(b, 64*(index+1)) - max(y, 64*index) >= .75*(b-y):
            words[index].append((x, text))
    return [[*box, "".join(text.replace(" ", "") for _, text in sorted(group))]
            for box, group in zip(mapping, words) if group]


def mobile_sheet(data):
    import io
    import json
    from engine.manga.dialogue import page_image

    strip, mapping = sheet(page_image(bytes(data)))
    output = io.BytesIO()
    strip.save(output, "PNG")
    return output.getvalue(), json.dumps(mapping)
