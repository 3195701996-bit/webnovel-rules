"""Fixed-layout reader for original files accepted by local import."""
from pathlib import Path

from flask import Blueprint, Response, abort

from engine import local_pdf
from server import novel_api, private_reading

bp = Blueprint("pdf_reader", __name__)


def is_pdf(key):
    return local_pdf.KEY.fullmatch(key) is not None


def _book(key):
    if not is_pdf(key):
        abort(404)
    directory = Path(novel_api.BOOKS_DIR) / key
    state = novel_api.load_book_state(str(directory / "_state.json")) or {}
    imported = state.get("local_import") or {}
    if imported.get("format") != "pdf" or not (directory / "original.pdf").is_file():
        abort(404)
    return directory, state


def reader(key):
    _, state = _book(key)
    return private_reading.render_reader("pdf_reader.html", book_key=key,
                                        title=state["book"]["name"], pages=state["local_import"]["page_count"])


@bp.get("/api/pdf/<key>/page/<int:number>.png")
def physical_page(key, number):
    directory, state = _book(key)
    if not 1 <= number <= state["local_import"]["page_count"]:
        abort(404)
    try:
        image = local_pdf.page_png(directory / "original.pdf", number)
    except Exception:
        abort(422, description="无法显示这张 PDF 原页")
    return Response(image, mimetype="image/png", headers={"Cache-Control": "private, no-store"})
