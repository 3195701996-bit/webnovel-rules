"""Private annotation API shared by the Web and embedded readers."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

from flask import Blueprint, Response, jsonify, render_template, request

from engine import excerpt_merge
from engine import novel_annotations as marks
from engine import annotation_archive, annotation_topics, book_transfer, vocabulary, vocabulary_anki
from engine.novel_locations import LocationError
from engine.txt_catalog import CatalogConflict, catalog_change
from server import novel_api, state

bp = Blueprint("novel_annotations", __name__)
MAX_BODY = 256 * 1024


@bp.errorhandler(LocationError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
def storage_error(_exc):
    return jsonify(ok=False, error="批注存储暂时不可用，请检查本地文件后重试"), 503


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    return response


def _body(limit=MAX_BODY):
    if request.content_length and request.content_length > limit:
        raise LocationError(f"批注请求最多 {limit // 1024} KiB", 413)
    raw = request.stream.read(limit + 1)
    if len(raw) > limit:
        raise LocationError(f"批注请求最多 {limit // 1024} KiB", 413)
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        body = None
    if not request.is_json or not isinstance(body, dict):
        raise LocationError("请提供 JSON 格式的批注对象")
    return body


@contextmanager
def _book(key, *, annotations=True):
    directory = Path(novel_api.BOOKS_DIR) / state._safe_seg(key, "书籍")
    if directory.is_symlink() or not directory.is_dir():
        raise LocationError("本机没有这本书", 404)
    try:
        with catalog_change(directory):
            path = directory / "_state.json"
            data = None if path.is_symlink() else state.load_book_state(str(path))
            if not isinstance(data, dict) or not isinstance(data.get("chapters"), list):
                raise LocationError("无法读取本书的本地目录", 409)
            if annotations:
                try:
                    annotation_archive.adopt(directory, data)
                except book_transfer.TransferError as exc:
                    raise LocationError(str(exc), exc.status) from exc
            yield directory, data
    except CatalogConflict as exc:
        raise LocationError("本书目录已变化，请刷新后核对", 409) from exc


@bp.get("/api/books/<book_key>/annotations")
def list_marks(book_key):
    with _book(book_key) as (directory, data):
        reply = {"ok": True, "items": marks.list_items(directory, data, request.args.get("chapter_url"))}
        if (data.get("local_import") or {}).get("format") == "epub":
            reply["epub_exchange"] = True
        return jsonify(reply)


@bp.post("/api/books/<book_key>/annotations")
def create_mark(book_key):
    body = _body()
    with _book(book_key) as (directory, data):
        item = marks.create(directory, data, body.get("url"), body.get("chapter_revision"), body.get("start"),
                            body.get("end"), body.get("quote"), body.get("color"), body.get("note"))
        return jsonify(ok=True, item=item)


@bp.post("/api/books/<book_key>/annotations/<ident>")
def edit_mark(book_key, ident):
    body = _body()
    with _book(book_key) as (directory, data):
        item = marks.change(directory, data, ident, body.get("revision"), style=(body.get("color"), body.get("note")))
        return jsonify(ok=True, item=item)


@bp.delete("/api/books/<book_key>/annotations/<ident>")
def delete_mark(book_key, ident):
    with _book(book_key) as (directory, data):
        marks.change(directory, data, ident, request.args.get("revision"))
        return jsonify(ok=True)


@bp.post("/api/books/<book_key>/annotations/<ident>/resolve")
def resolve_mark(book_key, ident):
    if _body():
        raise LocationError("定位请求应为空 JSON 对象")
    with _book(book_key) as (directory, data):
        return jsonify(ok=True, location=marks.resolve(directory, data, ident))


@bp.post("/api/books/<book_key>/annotations/export")
def export_marks(book_key):
    body = _body()
    with _book(book_key) as (directory, data):
        result = marks.export(directory, data, body.get("items"), body.get("include_notes", False))
        if body.get("vault_fields") is True:
            result["markdown"] = excerpt_merge.markdown(directory, data, result, body.get("include_notes", False))
    return jsonify(ok=True, **result)


@bp.post("/api/books/<book_key>/annotations/<ident>/vault-preview")
def vault_preview(book_key, ident):
    body = _body(1024 * 1024)
    with _book(book_key) as (directory, data):
        item = marks.get_item(directory, data, ident)
        result = excerpt_merge.preview(book_key, item, body.get("base"), body.get("disk"), body.get("include_notes"))
    return jsonify(ok=True, **result)


@bp.post("/api/books/<book_key>/annotations/<ident>/vault-merge")
def vault_merge(book_key, ident):
    body = _body()
    with _book(book_key) as (directory, data):
        revision = excerpt_merge.apply(directory, data, ident, body.get("revision"), body.get("fields"), body.get("include_notes"))
    return jsonify(ok=True, revision=revision)


@bp.post("/api/books/<book_key>/annotations/readest/export")
def export_readest(book_key):
    from engine import annotation_exchange
    body = _body()
    with _book(book_key) as (directory, data):
        result = annotation_exchange.export(directory, data, body.get("items"), body.get("include_notes", False))
    return jsonify(ok=True, **result)


@bp.post("/api/books/<book_key>/annotations/readest/import")
def import_readest(book_key):
    from engine import annotation_exchange
    body = _body(2 * 1024 * 1024 + 1024)  # file plus the confirmation envelope
    token = body.get("confirm", "")
    if not isinstance(token, str):
        raise LocationError("请先预览要导入的文件")
    with _book(book_key) as (directory, data):
        result = annotation_exchange.exchange(directory, data, body.get("file"), token)
    return jsonify(ok=True, **result)


@bp.get("/api/books/<book_key>/annotations/<ident>")
def get_mark(book_key, ident):
    with _book(book_key) as (directory, data):
        return jsonify(ok=True, item=marks.get_item(directory, data, ident))


@bp.post("/api/books/<book_key>/annotations/<ident>/tags")
def set_mark_tags(book_key, ident):
    body = _body()
    with _book(book_key) as (directory, data):
        return jsonify(ok=True, item=marks.change(directory, data, ident, body.get("revision"), tags=body.get("tags")))


def _annotated_books():
    root = Path(novel_api.BOOKS_DIR)
    if not root.is_dir():
        return
    pending = root.parent / annotation_archive.FOLDER
    restored = pending.is_dir() and any(pending.glob("*.json"))
    for directory in sorted(root.iterdir()):
        if (directory.name.startswith(".") or directory.is_symlink() or not directory.is_dir()
                or not ((directory / marks.STORE).is_file() or restored and (directory / "_state.json").is_file())):
            continue
        try:
            with _book(directory.name) as (_, data):
                title = (data.get("book") or {}).get("name") or "未命名作品"
                yield directory.name, title, marks.iter_items(directory, data)
        except LocationError as exc:
            if exc.status == 404:
                continue  # Book moved to trash during enumeration.
            raise
        except FileNotFoundError:
            if not directory.exists():
                continue
            raise


@bp.get("/api/annotations/topics")
def topic_list():
    try:
        page = int(request.args.get("page", 1))
        if page < 1:
            raise ValueError
    except ValueError:
        raise LocationError("页码应为正整数") from None
    return jsonify(ok=True, **annotation_topics.catalog(_annotated_books(), request.args.get("tag"), page))


@bp.get("/settings/excerpt-vault")
def excerpt_vault_page():
    return render_template("excerpt_vault.html")


@bp.get("/annotations/topics")
def topic_page():
    return render_template("annotation_topics.html")


@bp.get("/vocabulary")
def vocabulary_page():
    return render_template("vocabulary.html")


@bp.get("/vocabulary/anki")
def vocabulary_anki_page():
    return render_template("vocabulary_anki.html", book=request.args.get("book", ""))


@bp.get("/vocabulary/anki/reader-notetype.anki-json")
def vocabulary_anki_note_type():
    return Response(vocabulary_anki.note_type_text(), content_type="application/json; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="reader-notetype.anki-json"'})


@bp.get("/api/vocabulary/anki/editions")
def vocabulary_anki_editions():
    return jsonify(ok=True, items=vocabulary_anki.editions(state.DATA_DIR))


@bp.get("/api/vocabulary/anki/choices")
def vocabulary_anki_choices():
    return jsonify(ok=True, **vocabulary_anki.choices(state.DATA_DIR, request.args.get("edition"),
                                                       request.args.get("page", type=int)))


@bp.post("/api/vocabulary/anki/export")
def vocabulary_anki_export():
    data = vocabulary_anki.export_text(state.DATA_DIR, _body().get("ids"))
    return Response(data, content_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="reader-vocabulary.txt"'})


@bp.get("/api/vocabulary")
def vocabulary_list():
    page = request.args.get("page", "1")
    if not page.isascii() or not page.isdigit() or len(page) > 7:
        raise LocationError("页码无效")
    return jsonify(ok=True, **vocabulary.listing(state.DATA_DIR, book=request.args.get("book", ""),
                                                  due_only=request.args.get("due") == "1", page=int(page)))


@bp.post("/api/books/<book_key>/vocabulary")
def vocabulary_add(book_key):
    with _book(book_key, annotations=False) as (directory, book):
        card, created = vocabulary.remember(state.DATA_DIR, directory, book, _body())
    return jsonify(ok=True, card=card, created=created), 201 if created else 200


@bp.post("/api/vocabulary/<ident>/review")
def vocabulary_review(ident):
    data = _body()
    card = vocabulary.grade(state.DATA_DIR, ident, data.get("result"), data.get("version"))
    return jsonify(ok=True, card=card)


@bp.post("/api/vocabulary/<ident>/remove")
def vocabulary_remove(ident):
    vocabulary.remove(state.DATA_DIR, ident, _body().get("version"))
    return jsonify(ok=True)


@bp.get("/api/vocabulary/<ident>/original")
def vocabulary_original(ident):
    card = vocabulary.get(state.DATA_DIR, ident)
    with _book(card["book_key"], annotations=False) as (directory, book):
        return jsonify(ok=True, **vocabulary.original(card, directory, book))
