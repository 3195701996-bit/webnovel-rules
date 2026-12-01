"""Run the shared descreen operation on private comparison files with the server stopped."""
from engine.manga.image_validation import MAX_PAGE
from engine.manga.scan_enhancement import enhance_scan_page


def enhance(original, preview):
    with open(original, "rb") as source:
        pixels = enhance_scan_page(source.read(MAX_PAGE + 1))
    with open(preview, "wb") as output:
        output.write(pixels)
