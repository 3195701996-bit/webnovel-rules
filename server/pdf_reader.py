"""Fixed-layout reader for original files accepted by local import."""
from pathlib import Path

from flask import Blueprint, Response, abort, jsonify, request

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


@bp.post("/api/pdf/<key>/text-search")
def text_search(key):
    from pdfminer.psexceptions import PSException

    from engine import pdf_search

    directory, state = _book(key)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="检索参数无效"), 400
    page, offset = data.get("page", 1), data.get("offset", 0)
    n = state["local_import"]["page_count"]
    q = data.get("q")
    if (not isinstance(q, str) or not q.strip() or len(q) > 200 or "\0" in q or
            type(page) is not int or type(offset) is not int or not 1 <= page <= n or offset < 0):
        return jsonify(error="检索内容或位置无效"), 400
    try:
        result = pdf_search.search(directory / "original.pdf", q, page, offset, n)
    except (PSException, OSError, ValueError, TypeError, ArithmeticError):
        return jsonify(error="无法读取该 PDF 的文字层或文件限制提取"), 422
    return jsonify(result)
