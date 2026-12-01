"""Read the one-based page appended by Web and Android to a manga history label."""
import re


_PAGE = re.compile(r"P([0-9]{1,9})\s*\Z", re.IGNORECASE | re.ASCII)


def history_page(position):
    match = _PAGE.search(position) if isinstance(position, str) else None
    return int(match[1]) if match else 0


def history_label(position):
    return _PAGE.sub("", str(position or "")).strip()
