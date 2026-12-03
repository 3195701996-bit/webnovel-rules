"""Plan and write one EPUB from the same read-only snapshot of a subscription library."""
import hashlib
import re
from dataclasses import dataclass
from datetime import date

from engine.epub_export import EpubWriter
from engine.opds import address, excluded_official_edition
from server import rss_fulltext

# Bound a single export on phones. Read and compress one article at a time.
MAX_ISSUE_BYTES = 64 << 20


class IssueError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class IssueRules:
    title: str
    feeds: tuple[str, ...]
    unread: bool
    since: str
    until: str
    per_feed: int
    order: str

    @classmethod
    def from_query(cls, args):
        feeds = tuple(args.getlist("feed"))
        if not 1 <= len(feeds) <= 32 or any(not fid or len(fid) > 128 for fid in feeds):
            raise ValueError("请选择 1 至 32 个订阅")
        if len(set(feeds)) != len(feeds):
            raise ValueError("同一个订阅只能选择一次")
        title = args.get("title", "").strip()
        if not title or len(title) > 100 or any(ord(ch) < 32 or ord(ch) == 127 for ch in title):
            raise ValueError("请填写 1 至 100 个字符的期刊名称")
        unread = args.get("unread", "0")
        order = args.get("order", "feed")
        if unread not in ("0", "1") or order not in ("feed", "newest", "oldest"):
            raise ValueError("未读筛选或文章顺序无效")
        per_feed = args.get("per_feed", "20")
        if not re.fullmatch(r"[0-9]{1,3}", per_feed) or not 1 <= int(per_feed) <= 100:
            raise ValueError("每个订阅可选 1 至 100 篇")
        since, until = args.get("since", ""), args.get("until", "")
        for value in (since, until):
            if value:
                try:
                    if date.fromisoformat(value).isoformat() != value:
                        raise ValueError
                except ValueError:
                    raise ValueError("请输入有效的日期，格式为 YYYY-MM-DD") from None
        if until and since > until:
            raise ValueError("结束日期早于开始日期")
        return cls(title, feeds, unread == "1", since, until, int(per_feed), order)


def _selected(db, rules):
    db.create_function("excluded_edition", 1, excluded_official_edition, deterministic=True)
    conditions = ["feed=?", "(text!='' OR origin_text!='')", "NOT excluded_edition(link)",
                  "(catalog_id IS NULL OR NOT excluded_edition(catalog_id))",
                  """NOT EXISTS (SELECT 1 FROM rss_issue_exclusions e
                                 WHERE e.feed=articles.feed AND e.id=articles.id)"""]
    params = []
    if rules.unread:
        conditions.append("read=0")
    if rules.since:
        conditions.append("published>=?")
        params.append(rules.since)
    if rules.until:
        conditions.append("published!='' AND published<=?")
        params.append(rules.until + "T23:59:59Z")
    query = ("SELECT id,published FROM articles LEFT JOIN rss_issue_catalog_ids USING(feed,id) WHERE "
             + " AND ".join(conditions)
             + " ORDER BY published DESC, ordinal DESC, id LIMIT ?")
    sources, items = [], []
    for fid in rules.feeds:
        feed = db.execute("""SELECT title, EXISTS (SELECT 1 FROM rss_issue_exclusions e
                             WHERE e.feed=feeds.id AND e.id='') FROM feeds WHERE id=?""", (fid,)).fetchone()
        if feed is None:
            raise IssueError("所选订阅已移除，请重新选择", 404)
        name, excluded = feed
        rows = [] if excluded else db.execute(query, (fid, *params, rules.per_feed)).fetchall()
        sources.append({"id": fid, "title": name, "count": len(rows)})
        items.extend((fid, row["id"], row["published"]) for row in rows)
    if rules.order != "feed":
        # A stable sort preserves the chosen source order for simultaneous publications.
        dated = sorted((row for row in items if row[2]), key=lambda row: row[2], reverse=rules.order == "newest")
        items = dated + [row for row in items if not row[2]]
    return sources, items


def make_issue(db, rules, *, archive=None, revision=None):
    sources, items = _selected(db, rules)
    names = {source["id"]: source["title"] for source in sources}
    digest = hashlib.sha256()
    size = 0

    def include(value):
        nonlocal size
        raw = value.encode()
        size += len(raw)
        if size > MAX_ISSUE_BYTES:
            raise IssueError("本期内容超过 64 MiB，请缩小日期范围或每个订阅的篇数", 422)
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)

    include(rules.title)
    include("grouped" if rules.order == "feed" else "chronological")
    writer = EpubWriter(archive) if archive is not None else None
    sample = []
    for fid, eid, published in items:
        article = db.execute(f"SELECT title,author,link,{rss_fulltext.TEXT},{rss_fulltext.LABEL} FROM articles WHERE feed=? AND id=?", (fid, eid)).fetchone()
        heading, author, link, text, source_label = article
        original = address("", link) if link else ""
        for field in (fid, eid, names[fid], published, heading, author, original, text, source_label):
            include(field)
        if len(sample) < 5:
            sample.append({"feed": fid, "id": eid, "title": heading, "published": published})
        if writer:
            byline = " · ".join(filter(None, (names[fid], source_label, author, published.replace("T", " ").replace("Z", " UTC"))))
            writer.chapter(heading, text, {}, byline=byline, original_url=original)
    snapshot = digest.hexdigest()
    if revision is not None and revision != snapshot:
        raise IssueError("本期内容已变化，请重新预览后保存", 409)
    if writer:
        if not items:
            raise IssueError("没有符合条件的缓存正文，请调整范围", 422)
        sections = [(source["title"], source["count"]) for source in sources if source["count"]]
        writer.finish("rss-issue:" + snapshot, rules.title, "", "", sections=sections if rules.order == "feed" else ())
    return {"title": rules.title, "total": len(items), "revision": snapshot, "sources": sources, "sample": sample}
