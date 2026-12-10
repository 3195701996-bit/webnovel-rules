"""Durable work identifiers shared by native backups and the manga engine."""
import re


def manga_identity_source(source):
    """Canonical durable identity source; CopyManga transports share one work identity."""
    source = str(source or "")
    return "copymanga" if source in ("copymanga", "copymanga_web") else source


def manga_source_aliases(source):
    """Known transport aliases for a durable manga identity (never guess other sources)."""
    canonical = manga_identity_source(source)
    return ("copymanga", "copymanga_web") if canonical == "copymanga" else (canonical,)


def normalize_jm_id(comic_id):
    s = str(comic_id or "").strip()
    m = re.match(r"^(?:jm)?\s*(\d+)$", s, re.I)
    return m.group(1) if m else s


def _norm_comic_id(source, comic_id):
    return normalize_jm_id(comic_id) if source == "jm" else comic_id
