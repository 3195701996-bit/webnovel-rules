"""Find well-separated comic panels on the thumbnail already decoded by the reader."""

from io import BytesIO
from itertools import groupby

from PIL import Image, ImageOps

MAX_SIDE = 960
MAX_BYTES = 2 << 20
MAX_PANELS = 40
BOX = Image.Resampling.BOX


class PanelImageError(ValueError):
    pass


def _projection(mask, horizontal):
    w, h = mask.size
    return mask.resize((1, h) if horizontal else (w, 1), BOX).tobytes()


def _has_rule(mask, horizontal, pos):
    cross = mask.width if horizontal else mask.height
    band = (
        (0, max(0, pos - 1), cross, min(mask.height, pos + 2))
        if horizontal
        else (max(0, pos - 1), 0, min(mask.width, pos + 2), cross)
    )
    axes = mask.crop(band).getprojection()
    runs = [sum(1 for _ in group) for ink, group in groupby(axes[0 if horizontal else 1]) if ink]
    long_runs = [n for n in runs if n >= cross * 0.16]
    return max(long_runs, default=0) >= cross * 0.55 or sum(long_runs) >= cross * 0.72


def _captioned_gutter(mask, horizontal, density, margin):
    """Short captions can occupy the paper between two otherwise continuous rules."""
    cross = mask.width if horizontal else mask.height
    best = None
    start = 0
    while start < len(density):
        if density[start] > 56:
            start += 1
            continue
        end = start + 1
        while end < len(density) and density[end] <= 56:
            end += 1
        gap = end - start
        if (
            start >= margin
            and len(density) - end >= margin
            and max(4, round(cross * 0.007)) <= gap <= max(9, cross * 0.065)
            and min(density[start - 1], density[end]) >= 218
            and max(density[start], density[end - 1]) < 25
            and sum(density[start:end]) <= 40 * gap
            and all(_has_rule(mask, horizontal, pos) for pos in (start - 1, end))
        ):
            score = min(density[start - 1], density[end]) / 255 + gap / cross
            if best is None or score > best[0]:
                best = score, (start + end) // 2
        start = end
    return best


def _separator(mask, horizontal, page_size):
    """Find paper/ink gutters supported by a neighboring panel edge.

    A text baseline or a patch of sky can also be blank. A narrow gap needs a
    long ink edge on at least one side. On a long strip two richly drawn scenes
    may instead be set apart by a much larger empty interval.
    """
    density = _projection(mask, horizontal)
    length = len(density)
    cross = mask.width if horizontal else mask.height
    margin = max(14, round(length * 0.05), round(min(page_size) * 0.09))
    if length < 2 * margin:
        return None
    halo = max(3, min(12, round(cross * 0.025)))
    best = None
    start = 0
    while start < length:
        if density[start] > 2:
            start += 1
            continue
        end = start + 1
        while end < length and density[end] <= 2:
            end += 1
        gap = end - start
        if start >= margin and length - end >= margin and gap >= max(2, round(cross * 0.005)):
            left_pos = max(range(max(0, start - halo), start), key=density.__getitem__)
            right_pos = max(range(end, min(length, end + halo)), key=density.__getitem__)
            left, right = density[left_pos], density[right_pos]
            frame = max(left, right)
            # At least one fully blank scanline, or two convincing panel edges.
            clean = 0 in density[start:end] or min(left, right) >= 92
            framed = (
                clean
                and frame >= 94
                and min(left, right) >= 4
                and any(_has_rule(mask, horizontal, pos) for pos in (left_pos, right_pos))
            )
            strip = (
                horizontal
                and page_size[1] > page_size[0] * 2
                and cross >= page_size[0] * 0.6
                and gap >= max(12, cross * 0.15)
                and min(left, right) >= 18
            )
            if framed or strip:
                balance = min(start, length - end) / length
                score = min(gap / max(1, cross), 0.14) + frame / 512 + min(left, right) / 1024 + balance / 40
                if best is None or score > best[0]:
                    best = score, (start + end) // 2
        start = end
    return best or _captioned_gutter(mask, horizontal, density, margin)


def _panels(mask, direction):
    found = []

    def visit(bounds, depth):
        if depth > 16 or len(found) >= MAX_PANELS:
            raise OverflowError
        region = mask.crop(bounds)
        content = region.getbbox()
        if content is None:
            return
        trimmed = region.crop(content)
        # Reading rows take precedence when a gutter actually spans a full row.
        for horizontal in (True, False):
            cut = _separator(trimmed, horizontal, mask.size)
            if cut is None:
                continue
            x, y, r, b = bounds
            midpoint = cut[1]
            if horizontal:
                split = y + content[1] + midpoint
                parts = [(x, y, r, split), (x, split, r, b)]
            else:
                split = x + content[0] + midpoint
                parts = [(x, y, split, b), (split, y, r, b)]
                if direction == "rtl":
                    parts.reverse()
            for part in parts:
                visit(part, depth + 1)
            return
        found.append(bounds)

    try:
        visit((0, 0, mask.width, mask.height), 0)
    except OverflowError:
        return []
    if len(found) < 2:
        return []
    return [
        dict(x=x / mask.width, y=y / mask.height, w=(r - x) / mask.width, h=(b - y) / mask.height)
        for x, y, r, b in found
    ]


def _slanted_pair(mask, direction):
    # Straighten a sloping gutter for the same edge check. Enclose the entire
    # trapezoid on each side so a caption near the angled border stays visible.
    width, height = mask.size
    if min(mask.size) < 64 or mask.getbbox() is None:
        return []
    best = None
    for horizontal in (True, False):
        length, cross = (height, width) if horizontal else (width, height)
        for slope in (-0.25, -0.18, -0.12, -0.07, 0.07, 0.12, 0.18, 0.25):
            shift = cross * slope / 2
            if abs(shift) < 3 or abs(shift) > length * 0.25:
                continue
            transform = (1, 0, 0, slope, 1, -shift) if horizontal else (1, slope, -shift, 0, 1, 0)
            straight = mask.transform(
                mask.size, Image.Transform.AFFINE, transform, resample=Image.Resampling.NEAREST, fillcolor=0
            )
            cut = _separator(straight, horizontal, mask.size)
            if cut:
                score, mid = cut
                lower, upper = (mid - abs(shift)) / length, (mid + abs(shift)) / length
                if 0.07 < lower <= upper < 0.93 and (best is None or score > best[0]):
                    best = score, horizontal, lower, upper
    if best is None:
        return []
    _, horizontal, lower, upper = best
    if horizontal:
        return [dict(x=0.0, y=0.0, w=1.0, h=upper), dict(x=0.0, y=lower, w=1.0, h=1.0 - lower)]
    pair = [dict(x=0.0, y=0.0, w=upper, h=1.0), dict(x=lower, y=0.0, w=1.0 - lower, h=1.0)]
    return pair if direction == "ltr" else pair[::-1]


def detect(raw, direction):
    if direction not in ("ltr", "rtl"):
        raise PanelImageError("请选择从左到右或从右到左的阅读顺序")
    if not raw or len(raw) > MAX_BYTES:
        raise PanelImageError("分镜预览图为空或超过 2 MiB")
    try:
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as source:
            if max(source.size) > MAX_SIDE or getattr(source, "is_animated", False):
                raise PanelImageError("请使用长边至多 960 像素的单页缩略图")
            oriented = ImageOps.exif_transpose(source)
            if "A" in oriented.getbands() or oriented.mode == "P" or "transparency" in oriented.info:
                rgba = oriented.convert("RGBA")
                gray = Image.new("L", rgba.size, 255)
                gray.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
            else:
                gray = oriented.convert("L")
    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise PanelImageError("无法解码这页的分镜预览图") from exc
    # Try light gutters first; a page on black stock can have dark gutters.
    if gray.getextrema()[1] - gray.getextrema()[0] < 25:
        return []
    masks = [gray.point(lambda v: 255 if v < 210 else 0), gray.point(lambda v: 255 if v > 45 else 0)]
    for detector in (_panels, _slanted_pair):
        for mask in masks:
            panels = detector(mask, direction)
            if panels:
                return panels
    return []
