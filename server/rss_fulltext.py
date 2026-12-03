"""Bounded, generation-checked enrichment. Feed text remains the publisher snapshot."""
import time

from lxml import etree

from engine import opds, rss_fulltext

TEXT = "coalesce(nullif(origin_text,''), text)"
LABEL = """CASE WHEN origin_text!='' THEN '原站全文'
                WHEN feed_kind='content' THEN '订阅正文'
                WHEN feed_kind='summary' THEN '订阅摘要'
                WHEN feed_kind='link' THEN '订阅链接' ELSE '订阅缓存' END"""


def migrate(db):
    for table, columns in (
        ("feeds", (("full_text", "INTEGER NOT NULL DEFAULT 0"),)),
        ("articles", (("feed_kind", "TEXT NOT NULL DEFAULT 'legacy'"),
                      ("origin_text", "TEXT NOT NULL DEFAULT ''"),
                      ("origin_failed", "INTEGER NOT NULL DEFAULT 0"),
                      ("retry_after", "INTEGER NOT NULL DEFAULT 0"))),
    ):
        known = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        for name, spec in columns:
            if name not in known:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {spec}")
    db.execute("""CREATE INDEX IF NOT EXISTS rss_missing_originals ON articles(feed,retry_after,published DESC,ordinal DESC)
                  WHERE origin_text='' AND link!='' AND feed_kind IN ('summary','link')""")


def supplement(database, fid, generation):
    # Keep a refresh within the existing clients' timeouts. Next refresh continues
    # with untried articles before revisiting a previously unavailable original.
    deadline = time.monotonic() + 10
    for _ in range(8):
        if time.monotonic() >= deadline:
            break
        now = int(time.time())
        with database(write=True) as db:
            db.create_function("excluded_edition", 1, opds.excluded_official_edition, deterministic=True)
            row = db.execute("""
                SELECT a.id,a.link,a.text FROM articles a JOIN feeds f ON f.id=a.feed
                LEFT JOIN rss_issue_catalog_ids c ON c.feed=a.feed AND c.id=a.id
                WHERE a.feed=? AND f.generation=? AND f.full_text=1
                  AND a.feed_kind IN ('summary','link') AND a.origin_text='' AND a.link!='' AND a.retry_after<=?
                  AND NOT EXISTS (SELECT 1 FROM rss_enclosures e WHERE e.feed=a.feed AND e.id=a.id AND e.url=a.link)
                  AND NOT excluded_edition(a.link) AND (c.catalog_id IS NULL OR NOT excluded_edition(c.catalog_id))
                  AND NOT EXISTS (SELECT 1 FROM rss_issue_exclusions x
                                  WHERE x.feed=a.feed AND x.id IN ('',a.id))
                ORDER BY a.retry_after, a.published DESC, a.ordinal DESC LIMIT 1
            """, (fid, generation, now)).fetchone()
            if row is None:
                break
            # Reserve before network I/O. An interrupted attempt becomes retryable.
            db.execute("UPDATE articles SET retry_after=? WHERE feed=? AND id=?",
                       (now + 300, fid, row["id"]))
        try:
            text = rss_fulltext.fetch(row["link"], deadline)
            if text.split() == row["text"].split():
                text = ""
        except (ValueError, OSError, etree.LxmlError, RecursionError):
            text = ""
        with database(write=True) as db:
            db.execute("""UPDATE articles SET origin_text=?, origin_failed=?,
                                  retry_after=CASE WHEN ? THEN 0 ELSE retry_after END
                          WHERE feed=? AND id=? AND link=? AND feed_kind IN ('summary','link')
                            AND EXISTS (SELECT 1 FROM feeds WHERE id=? AND full_text=1 AND generation=?)""",
                       (text, not text, bool(text), fid, row["id"], row["link"], fid, generation))
