"""Personal edition labels with independent manual decisions and per-rule ownership."""

from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time
import unicodedata
from uuid import uuid4

from .app_utils import atomic_write


TYPES = ("txt", "epub", "cbz", "web", "download")
FILE = "import-tags.sqlite3"
RECEIPT = "_tag_intake.json"


class TagError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class IntakeWriteError(OSError):
    """The edition is durable but applying its intake rules must be retried."""


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def work_id(kind, key, source=""):
    if kind == "novel":
        return encoded([kind, key])
    if source == "jm":
        from engine.manga.jm import Jm

        key = Jm.normalize_id(key)
    return encoded([kind, "copymanga" if source == "copymanga_web" else source, key])


def work(ident):
    row = json.loads(ident)
    return dict(kind=row[0], source="" if len(row) == 2 else row[1], key=row[-1])


def provenance(source, fmt):
    return dict(source=source, import_type=fmt, at_ns=time.time_ns())


def record_intake(directory, source, fmt):
    receipt = provenance(source, fmt)
    atomic_write(Path(directory) / RECEIPT, receipt)
    return receipt


def read_intake(directory):
    path = Path(directory) / RECEIPT
    if path.is_symlink():
        raise OSError("入库来源记录无法读取")
    try:
        with path.open(encoding="utf-8") as stream:
            row = json.loads(stream.read(8193))
    except FileNotFoundError:
        return None
    except ValueError as exc:
        raise OSError("入库来源记录损坏") from exc
    if (
        not isinstance(row, dict)
        or type(row.get("at_ns")) is not int
        or not isinstance(row.get("source"), str)
        or row.get("import_type") not in TYPES
    ):
        raise OSError("入库来源记录无效")
    return row


def download_source(source, key):
    if source == "komga":
        return "komga:" + key.partition("~")[0]
    return "copymanga" if source == "copymanga_web" else source


@contextmanager
def database(directory, write=False):
    with closing(sqlite3.connect(Path(directory) / FILE, timeout=10)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS rules (id TEXT PRIMARY KEY, spec TEXT NOT NULL, since_ns INTEGER NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS revisions (work TEXT PRIMARY KEY, revision INTEGER NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS decisions (work TEXT, tag TEXT, manual INTEGER, PRIMARY KEY(work,tag))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS links (work TEXT, tag TEXT, rule TEXT, PRIMARY KEY(work,tag,rule))"
        )
        db.execute("CREATE INDEX IF NOT EXISTS links_by_rule ON links(rule,work)")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def listing(db):
    row = db.execute("SELECT revision FROM config WHERE id=1").fetchone()
    return dict(
        revision=row[0] if row else 0,
        rules=[json.loads(spec) for (spec,) in db.execute("SELECT spec FROM rules ORDER BY rowid")],
        import_types=list(TYPES),
    )


def checked(value, current):
    if type(value) is not int or value != current:
        raise TagError("记录已变化，请重新读取并预览", 409)


def label(value, limit=150):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or any(unicodedata.category(c) in ("Cc", "Cs") for c in value)
    ):
        raise TagError("标签或来源标识无效")
    return unicodedata.normalize("NFC", value.strip())


def rule(value):
    if not isinstance(value, dict) or set(value) - {"id", "source", "import_type", "tags"}:
        raise TagError("规则格式无效")
    ident, src, fmt, tags = (value.get(k, "") for k in ("id", "source", "import_type", "tags"))
    if not isinstance(ident, str) or len(ident) > 64 or fmt not in ("", *TYPES):
        raise TagError("规则标识或导入类型无效")
    src = label(src, 256) if src != "" else ""
    if not src and not fmt:
        raise TagError("至少选择一种来源或导入类型")
    if not isinstance(tags, list) or not 1 <= len(tags) <= 32:
        raise TagError("每条规则需有 1 至 32 个标签")
    return dict(id=ident, source=src, import_type=fmt, tags=list(dict.fromkeys(label(t) for t in tags)))


def matches(spec, intake):
    return all(not spec[k] or spec[k] == intake.get(k) for k in ("source", "import_type"))


def touch(db, ident):
    db.execute(
        "INSERT INTO revisions VALUES(?,1) ON CONFLICT(work) DO UPDATE SET revision=revision+1", (ident,)
    )


def read_tags(db, ident):
    r = db.execute("SELECT revision FROM revisions WHERE work=?", (ident,)).fetchone()
    manual, suppressed = [], []
    for tag, pin in db.execute("SELECT tag,manual FROM decisions WHERE work=? ORDER BY tag", (ident,)):
        (manual if pin else suppressed).append(tag)
    automatic = sorted(
        {v[0] for v in db.execute("SELECT DISTINCT tag FROM links WHERE work=?", (ident,))}
        - set(suppressed)
    )
    return dict(
        work=work(ident),
        revision=r[0] if r else 0,
        manual=manual,
        automatic=automatic,
        suppressed=suppressed,
        tags=sorted(set(manual) | set(automatic)),
    )


def edit_tag(db, ident, revision, op, tag):
    tag = label(tag)
    before = read_tags(db, ident)
    checked(revision, before["revision"])
    if op not in ("add", "remove"):
        raise TagError("请选择添加或移除标签")
    if tag not in before["manual" if op == "add" else "suppressed"]:
        db.execute(
            "INSERT INTO decisions VALUES(?,?,?) ON CONFLICT(work,tag) DO UPDATE SET manual=excluded.manual",
            (ident, tag, int(op == "add")),
        )
        touch(db, ident)
    return read_tags(db, ident)


def intake(directory, ident, origin):
    # The receipt is written with the media on its first successful publication.
    # A retry after a labeling I/O failure can finish without admitting a legacy
    # edition to a rule created or edited after that publication.
    if (
        not isinstance(origin, dict)
        or type(origin.get("at_ns")) is not int
        or not (Path(directory) / FILE).exists()
    ):
        return
    try:
        with database(directory, True) as db:
            changed = False
            for rid, spec in db.execute(
                "SELECT id,spec FROM rules WHERE since_ns<=?", (origin["at_ns"],)
            ):
                spec = json.loads(spec)
                if matches(spec, origin):
                    for tag in spec["tags"]:
                        changed |= bool(
                            db.execute(
                                "INSERT OR IGNORE INTO links VALUES(?,?,?)", (ident, tag, rid)
                            ).rowcount
                        )
            if changed:
                touch(db, ident)
    except sqlite3.Error as exc:
        raise IntakeWriteError("作品已入库，自动标签写入失败，请重试导入") from exc


def plan(db, revision, spec, delete, catalog):
    current = listing(db)
    checked(revision, current["revision"])
    if type(delete) is not bool or delete and not spec["id"]:
        raise TagError("规则操作无效")
    if spec["id"] and not any(r["id"] == spec["id"] for r in current["rules"]):
        raise TagError("规则已移除，请重新加载", 409)
    owned = {}
    for ident, tag in db.execute("SELECT work,tag FROM links WHERE rule=?", (spec["id"],)):
        owned.setdefault(ident, set()).add(tag)
    items = []
    for ident in sorted(owned.keys() | catalog.keys()):
        item = catalog.get(ident)
        old = owned.get(ident, set())
        if not item and not delete:
            # An offline work cannot gain new associations. Withdrawing an output
            # tag still retires this rule's contribution everywhere.
            wanted = old.intersection(spec["tags"])
        else:
            wanted = set(spec["tags"]) if item and not delete and matches(spec, item) else set()
        add, remove = sorted(wanted - old), sorted(old - wanted)
        if add or remove:
            items.append(
                dict(
                    work=work(ident),
                    title=item["title"] if item else work(ident)["key"],
                    add=add,
                    remove=remove,
                )
            )
    token = sha256(encoded([current["revision"], spec, delete, items]).encode()).hexdigest()
    return dict(revision=current["revision"], token=token, items=items)


def apply(db, revision, spec, delete, catalog, token, selected):
    preview = plan(db, revision, spec, delete, catalog)
    if token != preview["token"]:
        raise TagError("匹配作品已变化，请重新预览", 409)
    rid = spec["id"] or uuid4().hex
    selectable = set()
    for row in preview["items"]:
        ref = row["work"]
        ident = work_id(ref["kind"], ref["key"], ref["source"])
        if row["add"]:
            selectable.add(ident)
        for tag in row["remove"]:
            db.execute("DELETE FROM links WHERE work=? AND tag=? AND rule=?", (ident, tag, rid))
        if ident in selected:
            db.executemany(
                "INSERT OR IGNORE INTO links VALUES(?,?,?)", ((ident, t, rid) for t in row["add"])
            )
        if row["remove"] or ident in selected:
            touch(db, ident)
    if selected - selectable:
        raise TagError("只能回填本次预览中可添加关联的作品")
    if delete:
        db.execute("DELETE FROM rules WHERE id=?", (rid,))
    else:
        db.execute(
            "INSERT INTO rules VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET spec=excluded.spec,since_ns=excluded.since_ns",
            (rid, encoded(dict(spec, id=rid)), time.time_ns()),
        )
    db.execute("INSERT INTO config VALUES(1,1) ON CONFLICT(id) DO UPDATE SET revision=revision+1")
    return listing(db)


def effective(directory):
    if not (Path(directory) / FILE).exists():
        return {}
    with database(directory) as db:
        rows = db.execute("""SELECT work,tag FROM decisions WHERE manual=1 UNION
            SELECT l.work,l.tag FROM links l WHERE NOT EXISTS
            (SELECT 1 FROM decisions d WHERE d.work=l.work AND d.tag=l.tag AND d.manual=0)""")
        result = {}
        for ident, tag in rows:
            result.setdefault(ident, []).append(tag)
        return result
