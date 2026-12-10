"""Local drawings shared by manga guide and panel editing tests."""
from io import BytesIO

from PIL import Image, ImageDraw

COLORS = ["#c99c5e", "#6d939b", "#749069", "#ad7886"]
RECTS = [(4, 4, 395, 165), (4, 186, 115, 352), (136, 186, 255, 352), (276, 186, 395, 352)]


def sheet(number):
    im = Image.new("RGB", (400, 360), "#fff")
    draw = ImageDraw.Draw(im)
    for i, (x, y, right, bottom) in enumerate(RECTS if number < 3 else [(4, 4, 395, 352)]):
        draw.rectangle((x, y, right, bottom), fill=COLORS[(i + number - 1) % 4], outline="#282628", width=2)
        draw.ellipse((x + 12, y + 9, x + 32, y + 29), fill="#f7dfae")
        draw.polygon([(x + 2, bottom - 5), (x + 40, bottom - 36),
                      (right - 2, bottom - 12), (right - 2, bottom - 2)], fill="#474a50")
        draw.text((x + 4, bottom - 17), f"COAST / {number}.{i + 1}", fill="white")
    out = BytesIO()
    im.resize((1200, 1080)).save(out, "PNG")
    return out.getvalue()
