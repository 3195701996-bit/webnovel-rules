"""Request-scoped protection for automatic reader records, shared by both clients."""
from urllib.parse import parse_qs, urlsplit

from flask import jsonify, make_response, render_template, request

RECORD_WRITES = frozenset({
    "novel.api_book_progress_save", "manga.api_manga_history_save",
    "novel_recap.passages", "book_activity.sessions", "reading_stats.record",
    "manga_read_lists.position", "reading_position.apply",
    "novel.parallel_reading.parallel_reading", "home_libraries.sync_progress",
    "manga.api_manga_reading_priority",
})


def requested():
    return request.args.get("private") == "1" or request.headers.get("X-Reader-Private") == "1"


def render_reader(template, **context):
    private = requested()
    response = make_response(render_template(template, private=private, **context))
    response.vary.add("X-Reader-Private")
    if private:
        response.cache_control.no_store = True
    return response


def protect_record():
    if request.method != "POST" or request.endpoint not in RECORD_WRITES:
        return
    private = requested()
    if not private and request.referrer:
        # Same-origin fetch and sendBeacon can both supply the reader URL.
        # Other tabs and requests with blocked referrers never share a mode flag.
        try:
            ref = urlsplit(request.referrer)
            origin = urlsplit(request.host_url)
            private = ((ref.scheme, ref.netloc) == (origin.scheme, origin.netloc)
                       and (ref.path == "/manga_reader" or ref.path.startswith("/reader/"))
                       and parse_qs(ref.query).get("private", [""])[0] == "1")
        except ValueError:
            pass
    if private:
        return jsonify(ok=False, code="private_reading", error="本次无痕阅读不保存阅读记录"), 409
