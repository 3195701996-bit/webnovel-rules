"""Recreate the original surveying examples for the physical-page search tests."""

import sys
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas


def draw_record(page):
    page.setStrokeGray(0.7)
    page.setFillGray(0.12)
    page.setFont("Helvetica-Bold", 16)
    page.drawString(24, 430, "Estuary field record")
    page.setFont("Helvetica", 9)
    page.drawRightString(338, 432, "Survey crew  /  July")
    page.line(24, 416, 336, 416)
    page.line(180, 404, 180, 61)
    page.setFont("Helvetica-Bold", 9)
    page.drawString(24, 398, "WEST CHANNEL")
    page.drawString(191, 398, "EAST CHANNEL")

    page.setFont("Helvetica", 9)
    columns = [
        (24, ["A steady tide at the quay.", "Rod readings (m)", "08:00     1.48",
              "08:30     1.57", "09:00     1.62"]),
        (191, ["Soundings taken at low tide.", "Distance        Depth", "15 m             4.3 m",
               "30 m             4.6 m", "45 m             4.1 m"]),
    ]
    for x, lines in columns:
        for index, text in enumerate(lines):
            page.drawString(x, 361 - 15 * index, text)

    page.setStrokeGray(0.32)
    profile = page.beginPath()
    profile.moveTo(30, 222)
    for point in [(66, 232), (103, 249), (148, 242)]:
        profile.lineTo(*point)
    page.drawPath(profile)
    page.setFont("Helvetica", 9)
    page.drawString(30, 206, "Water level at the west quay")
    page.drawString(191, 163, "Depth under the piling frame.")
    page.line(24, 64, 336, 64)
    page.drawString(24, 45, "Archive copy  /  Coastal engineering")

    page.setFillGray(0)
    page.setFont("Helvetica", 14)
    page.drawString(24, 380, "West: Survey mark A")
    page.drawString(191, 186, "East: Survey mark B")
    page.setFont("STSong-Light", 13)
    page.drawString(30, 100, "潮位复测")
    page.drawString(193, 115, "航道净")
    page.drawString(193, 100, "空复核")


def draw_scan(page):
    bitmap = Image.new("RGB", (360, 460), "white")
    pen = ImageDraw.Draw(bitmap)
    pen.line([(0, 215), (80, 190), (180, 160), (300, 182), (340, 202)], fill="navy", width=4)
    pen.text((32, 84), "Survey mark", fill="black")
    page.drawImage(ImageReader(bitmap), 0, 0, width=360, height=460)


def main(output):
    output.mkdir(parents=True, exist_ok=True)
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    survey = canvas.Canvas(str(output / "survey.pdf"), pagesize=(360, 460), invariant=1)
    draw_record(survey)
    survey.showPage()
    survey.setPageSize((460, 360))
    survey.setPageRotation(90)
    draw_record(survey)
    survey.showPage()
    survey.setPageRotation(0)
    survey.setPageSize((360, 460))
    draw_scan(survey)
    survey.showPage()
    survey.save()

    scan = canvas.Canvas(str(output / "scan.pdf"), pagesize=(360, 460), invariant=1)
    draw_scan(scan)
    scan.showPage()
    scan.save()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
