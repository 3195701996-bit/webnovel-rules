"""Browser-local, read-only loans backed by an explicit selection on the server."""
import hashlib
import io
import json
from pathlib import Path
import re
import secrets
import time

from flask import (Blueprint, abort, current_app, g, jsonify, redirect, render_template,
                   request, send_file, url_for)

from engine import novel_locations
from engine.app_utils import atomic_write, cache_key_of, chapter_cache_keys, _read_json
from engine.epub_assets import asset_path
from engine.reader_export import local_book_cover
from server import state

bp = Blueprint("borrow", __name__, url_prefix="/borrow")
COOKIE = "wr_borrow"
AGE = 30 * 86400


def _file(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token or ""):
        return None
    return Path(state.DATA_DIR, "borrow_sessions", hashlib.sha256(token.encode()).hexdigest() + ".json")


def guard():
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    g.borrow_guest = True
    if request.blueprint == bp.name and request.endpoint != "borrow.setup":
        return None
    document = request.headers.get("Sec-Fetch-Dest") == "document"
    if request.method in ("GET", "HEAD") and (document or not request.path.startswith("/api/")):
        return redirect(url_for("borrow.shelf"))
    return jsonify(error="请从临时借阅书架阅读"), 403


def protect_browser_history(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "private, no-store"
    if (response.mimetype == "text/html" and not response.direct_passthrough
            and request.blueprint != bp.name and not response.is_streamed
            and "attachment" not in response.headers.get("Content-Disposition", "").lower()):
        body = response.get_data()
        body = re.sub(br"(<head(?:\s[^>]*)?>)", br'\1<script src="/static/js/borrow_guard.js"></script>',
                      body, count=1, flags=re.I)
        response.set_data(body)


def _auth():
    return current_app.config["BORROW_AUTH"]


@bp.before_request
def desktop_only():
    from engine.config import IS_MOBILE
    if IS_MOBILE:
        abort(404)


@bp.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _segment(value):
    return isinstance(value, str) and value not in ("", ".", "..") and not any(c in value for c in "/\\\0")


def _choices():
    works = [{"key": b["key"], "source": "", "title": b["name"], "hint": b["author"]} for b in state._scan_books()
             if b["done"] and _segment(b["key"])]
    comics = _read_json(state.MANGA_LIBRARY_FILE, [])
    for item in comics if isinstance(comics, list) else []:
        if not isinstance(item, dict):
            continue
        source, key = item.get("source"), item.get("comic_id")
        if _segment(source) and _segment(key) and state._scan_downloaded_chapters(source, key):
            works.append({"key": key, "source": source, "title": item.get("title") or key, "hint": source})
    return {hashlib.sha256(json.dumps([b["source"], b["key"]]).encode()).hexdigest(): b for b in works}


def _render(**data):
    return render_template("borrow_shelf.html", **data)


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    enabled, verify, _ = _auth()
    if not enabled():
        return _render(mode="setup", enabled=False)
    choices = _choices()
    if request.method == "GET":
        return _render(mode="setup", enabled=True, choices=choices)
    ids = list(dict.fromkeys(request.form.getlist("works")))
    if request.form.get("ready") != "1":
        return _render(mode="setup", enabled=True, choices=choices, error="请允许此浏览器同步借阅标签页。"), 400
    if not ids or any(i not in choices for i in ids):
        return _render(mode="setup", enabled=True, choices=choices, error="请重新选择已下载的作品。"), 400
    error, status = verify(request.form.get("password", "").strip())
    if error:
        return _render(mode="setup", enabled=True, choices=choices, error=error), status
    token = secrets.token_urlsafe(32)
    path = _file(token)
    path.parent.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for old in path.parent.glob("*.json"):
        try:
            if old.stat().st_mtime < now - AGE:
                old.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
    atomic_write(str(path), {"works": [choices[i] for i in ids], "until": now + AGE})
    response = redirect(url_for("borrow.shelf"), 303)
    response.delete_cookie("wr_auth")
    response.set_cookie(COOKIE, token, max_age=AGE, httponly=True, secure=request.is_secure, samesite="Strict")
    response.set_cookie("wr_borrow_view", "1", max_age=AGE, secure=request.is_secure, samesite="Lax")
    return response


def _works():
    path = _file(request.cookies.get(COOKIE))
    loan = _read_json(path, {}) if path else {}
    if not loan or loan.get("until", 0) <= time.time():
        return []
    return loan["works"]


@bp.get("/")
def shelf():
    if not request.cookies.get(COOKIE):
        return redirect(url_for("borrow.setup"))
    return _render(mode="shelf", works=_works(), history_id=_file_id())


def _file_id():
    path = _file(request.cookies.get(COOKIE))
    return path.stem[:20] if path else ""


@bp.post("/end")
def end():
    if not request.cookies.get(COOKIE):
        abort(403)
    enabled, verify, owner = _auth()
    if not enabled():
        abort(403)
    error, status = verify(request.form.get("password", "").strip())
    if error:
        return _render(mode="shelf", works=_works(), error=error, history_id=_file_id()), status
    path = _file(request.cookies.get(COOKIE))
    if path:
        path.unlink(missing_ok=True)
    response = owner(redirect("/library?view=settings", 303))
    response.delete_cookie(COOKIE)
    response.delete_cookie("wr_borrow_view")
    return response


def _work(number):
    works = _works()
    if number < 1 or number > len(works):
        abort(404)
    return works[number - 1]


def _novel(work):
    root = Path(state.BOOKS_DIR).resolve()
    directory = root / work["key"]
    path = directory / "_state.json"
    if path.resolve() != path:
        abort(404)
    book = state.load_book_state(str(path))
    if not book:
        abort(404)
    return directory, book


def _chapters(work):
    if work["source"]:
        source, key = work["source"], work["key"]
        downloaded = set(state._scan_downloaded_chapters(source, key))
        names = {str(r["id"]): r.get("name") or str(r["id"]) for r in state._manga_cached_chapters(source, key)
                 if isinstance(r, dict) and "id" in r}
        return [(ident, names.get(ident, ident)) for ident in dict.fromkeys([*names, *sorted(downloaded)])
                if ident in downloaded and _segment(ident)]
    directory, book = _novel(work)
    rows = book.get("chapters", [])
    urls = novel_locations.chapter_urls(rows)
    ambiguous = novel_locations.ambiguous_cache_keys(urls)
    keys = chapter_cache_keys(str(directory))
    unique_legacy = urls.count("") == 1
    return [(str(i), novel_locations.chapter_name(row, i)) for i, (row, url) in enumerate(zip(rows, urls), 1)
            if isinstance(row, dict) and (url or unique_legacy) and cache_key_of(url) in keys and cache_key_of(url) not in ambiguous]


@bp.get("/book/<int:number>")
def book(number):
    work = _work(number)
    return _render(mode="book", work=work, number=number, chapters=_chapters(work))


def _pages(work, chapter, wanted=None):
    replica = state._manga_reader_replica(work["source"], work["key"], chapter)
    bases = replica.directories if replica else state._manga_local_media_dirs(
        work["source"], work["key"], chapter, downloaded_only=True)
    pages = {}
    for base in bases:
        directory = Path(base)
        # The configured cache itself may be on a separate volume.
        allowed = any(directory.resolve().is_relative_to(Path(root).resolve() / source / work["key"])
                      for root in (state.MANGA_DOWNLOADS_DIR, state.MANGA_CACHE_DIR)
                      for source in state.manga_source_aliases(work["source"]))
        if not allowed or directory.is_symlink():
            continue
        for file in sorted(directory.iterdir()):
            if not file.stem.isascii() or not file.stem.isdigit():
                continue
            index = int(file.stem)
            if wanted is not None and index != wanted or replica and index >= replica.page_count:
                continue
            if not file.is_symlink() and state._is_manga_image_file(str(file)):
                pages.setdefault(index, file)
                if wanted is not None:
                    return pages
    return pages


@bp.get("/book/<int:number>/chapter/<ident>")
def chapter(number, ident):
    work = _work(number)
    title = dict(_chapters(work)).get(ident)
    if title is None:
        abort(404)
    data = dict(mode="chapter", work=work, number=number, ident=ident, title=title, history_id=_file_id())
    if work["source"]:
        return _render(**data, pages=sorted(_pages(work, ident)))
    directory, metadata = _novel(work)
    rows = metadata["chapters"]
    url = novel_locations.chapter_urls(rows)[int(ident) - 1]
    file = directory / (cache_key_of(url) + ".cache")
    if file.is_symlink() or not file.is_file():
        abort(404)
    try:
        payload = novel_locations.chapter_payload(rows, int(ident), file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        abort(404)
    lines = novel_locations.visible_lines(payload)
    return _render(**data, lines=lines, images=payload["images"])


@bp.get("/book/<int:number>/picture/<ident>/<int:page>")
def picture(number, ident, page):
    work = _work(number)
    if not work["source"] or ident not in dict(_chapters(work)):
        abort(404)
    file = _pages(work, ident, page).get(page)
    return send_file(file) if file else abort(404)


@bp.get("/book/<int:number>/asset/<name>")
def illustration(number, name):
    work = _work(number)
    if work["source"]:
        abort(404)
    directory, _ = _novel(work)
    try:
        path = asset_path(directory, name)
    except ValueError:
        abort(404)
    return send_file(path) if path.is_file() and not path.is_symlink() else abort(404)


@bp.get("/book/<int:number>/cover")
def cover(number):
    work = _work(number)
    if work["source"]:
        chapters = _chapters(work)
        pages = _pages(work, chapters[0][0]) if chapters else {}
        if pages:
            return send_file(pages[min(pages)])
    else:
        directory, meta = _novel(work)
        try:
            name, data, _ = local_book_cover(directory, meta.get("book", {}), meta.get("local_import") or {})
            if data:
                return send_file(io.BytesIO(data), download_name=name)
        except (OSError, ValueError):
            pass
    return "", 204
