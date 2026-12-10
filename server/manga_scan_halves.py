from pathlib import Path
from tempfile import TemporaryFile
from zipfile import BadZipFile

from flask import Blueprint, abort, jsonify, request, send_file

from engine.manga import panel_edits, scan_halves as scan
from server.state import _err_json

bp = Blueprint('scan_halves', __name__, url_prefix='/api/manga/local_cbz/<comic_id>')
CHAPTER = '/chapter/<chapter_id>'


@bp.route(CHAPTER + '/scan-half/<int:page>', methods=['GET', 'POST'])
def settings(comic_id, chapter_id, page):
    from server.manga_api import _half_spread_chapter
    directory, count = _half_spread_chapter(comic_id, chapter_id)
    if not 1 <= page <= count:
        abort(404)
    try:
        if request.method == 'POST':
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                abort(400)
            scan.edit(directory, page, body)
        return jsonify(scan.inspect_page(directory, page))
    except (ValueError, OSError) as exc:
        return _err_json(str(exc), 409)


@bp.get(CHAPTER + '/scan-half/<int:page>/<int:seam>/<side>')
def image(comic_id, chapter_id, page, seam, side):
    from server.manga_api import _half_spread_chapter
    directory, count = _half_spread_chapter(comic_id, chapter_id)
    if not 1 <= page <= count or side not in scan.SIDES:
        abort(404)
    path = scan.crop_file(directory, page, seam, side)
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype='image/png', conditional=True)


@bp.get('/scan-halves.cbz')
def download(comic_id):
    return _download(comic_id, scan.export, '扫描分半版.cbz')


@bp.route(CHAPTER + '/panel-edit/<int:page>', methods=['GET', 'PUT'])
def panel_settings(comic_id, chapter_id, page):
    from server.manga_api import _half_spread_chapter
    directory, count = _half_spread_chapter(comic_id, chapter_id)
    if not 1 <= page <= count:
        abort(404)
    edit = None
    if request.method == 'PUT':
        if (request.content_length or 0) > 8192:
            abort(413)
        edit = request.get_json(silent=True)
        if not isinstance(edit, dict):
            abort(400)
    try:
        return jsonify(panel_edits.inspect_page(directory, page, request.args.get('direction', 'ltr'), edit))
    except (ValueError, OSError, BadZipFile) as exc:
        return _err_json(str(exc), 409)


@bp.get('/panel-edits.cbz')
def panel_download(comic_id):
    return _download(comic_id, panel_edits.export, '分镜校订版.cbz')


def _download(comic_id, exporter, name):
    from server.manga_api import CBZ_SOURCE, MANGA_DOWNLOADS_DIR, _safe_comic_id
    directory = Path(MANGA_DOWNLOADS_DIR, CBZ_SOURCE, _safe_comic_id(CBZ_SOURCE, comic_id))
    stream = TemporaryFile()
    try:
        exporter(directory, stream)
        size = stream.tell()
        stream.seek(0)
        response = send_file(stream, download_name=name, as_attachment=True,
                             mimetype='application/vnd.comicbook+zip')
        response.content_length = size
        response.call_on_close(stream.close)
        return response
    except (OSError, ValueError, BadZipFile) as exc:
        stream.close()
        return _err_json(str(exc), 409)
    except BaseException:
        stream.close()
        raise
