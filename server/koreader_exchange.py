"""Edition check for the browser's local KOReader file exchange."""
import hashlib

from flask import Blueprint, jsonify, render_template

from server.imported_file import open_original
from server.pdf_reader import _book

bp = Blueprint("koreader_exchange", __name__)


@bp.get("/settings/reading-device")
def settings():
    return render_template("koreader_exchange.html")


@bp.get("/api/reading-device/pdf/<key>")
def edition(key):
    directory, state = _book(key)  # exact SHA-256 key assigned at original PDF import
    digest = hashlib.md5(usedforsecurity=False)
    try:
        stream = open_original(directory / "original.pdf", key.removeprefix("local_pdf_"))
    except FileNotFoundError as exc:
        return jsonify(error=str(exc)), 404
    except ValueError as exc:
        return jsonify(error=str(exc)), 409
    with stream as pdf:
        # KOReader frontend/util.lua partialMD5: 1 KiB samples at 0, 1, 4, 16… KiB.
        for offset in (0, *(1024 << (2 * n) for n in range(11))):
            pdf.seek(offset)
            sample = pdf.read(1024)
            if not sample:
                break
            digest.update(sample)
    return jsonify(title=state["book"]["name"], pages=state["local_import"]["page_count"],
                   partial_md5=digest.hexdigest())
