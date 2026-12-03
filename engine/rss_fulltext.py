"""Read a public article linked by an opted-in feed using the shared bounded transport."""
import re
import time
from contextlib import ExitStack
from threading import Lock
from urllib.parse import urlsplit

from lxml import html
from urllib3.exceptions import InvalidHeader
from urllib3.util.retry import Retry

from . import opds, web_capture
from .fetcher import Fetcher
from .manga.base import html_fromstring_safe

_cooldowns = {}
_lock = Lock()


def _defer(error):
    try:
        delay = Retry().parse_retry_after(error.retry_after) if error.retry_after else 300
    except (InvalidHeader, ValueError, OverflowError):
        delay = 300
    now = time.monotonic()
    with _lock:
        for key in [k for k, until in _cooldowns.items() if until <= now]:
            del _cooldowns[key]
        host = urlsplit(error.url).netloc
        _cooldowns[host] = max(_cooldowns.get(host, 0), now + min(delay, 2**31))


def fetch(link, deadline):
    slot = ExitStack()

    def admit(url):
        url = web_capture.source_url(url)
        if opds.excluded_official_edition(url):
            raise ValueError("原文不可读取")
        host = urlsplit(url).netloc
        slot.close()  # A redirect starts a fresh, independently limited host request.
        with _lock:
            if _cooldowns.get(host, 0) > time.monotonic():
                raise ValueError("原站要求稍后再试")
        state = Fetcher._state_for(host)
        if not state.sem.acquire(timeout=max(0, deadline - time.monotonic())):
            raise TimeoutError("原站请求仍在排队")
        slot.callback(state.sem.release)
        Fetcher._throttle(state, host, state.rate_n, state.rate_ms, deadline=deadline)

    with slot:
        try:
            _, media, decoded = web_capture.read_page(
                link, validate_url=admit, timeout=max(0, min(8, deadline - time.monotonic())))
        except web_capture.CaptureError as exc:
            error = exc.__cause__
            if isinstance(error, opds.ResourceHTTPError) and (
                    error.status == 429 or (error.status == 503 and error.retry_after)):
                _defer(error)
            raise
    if Fetcher._looks_blocked(decoded):
        raise ValueError("原站未提供公开正文")
    if media == "text/plain":
        text = decoded.strip()
    else:
        root = html_fromstring_safe(html, decoded).getroottree().getroot()
        if root.get("hidden") is not None or root.get("aria-hidden", "").lower() == "true":
            raise ValueError("原文未公开显示")
        if (root.xpath("//*[@itemprop='isAccessibleForFree' and translate(@content,'FALSE','false')='false']") or
                root.xpath("//input[translate(@type,'PASSWORD','password')='password']") or
                any(re.search(r'"isAccessibleForFree"\s*:\s*"?false\b', s, re.IGNORECASE)
                    for s in root.xpath("//script[@type='application/ld+json']/text()"))):
            raise ValueError("原文受访问限制")
        for node in root.xpath("//*[@inert or @style]"):
            style = re.sub(r"\s+", "", node.get("style", "").lower())
            if (node.get("inert") is not None or "display:none" in style or "visibility:hidden" in style):
                if node.getparent() is None:
                    raise ValueError("原文未公开显示")
                node.drop_tree()
        _, text = web_capture.article_content(root)
        if not root.xpath("//article|//main|//*[@role='main']|//p"):
            raise ValueError("未找到文章正文")
    if (not text.strip() or len(text) > web_capture.LIMIT or web_capture.CONTROLS.search(text)
            or re.search(r"(?:登录|订阅|付费)后(?:方可|可|继续)?(?:阅读|查看)(?:全文|剩余内容)|"
                         r"(?:sign in|subscribe) to (?:read|continue reading)", text, re.IGNORECASE)):
        raise ValueError("原文未提供可读取的正文")
    return text.strip()
