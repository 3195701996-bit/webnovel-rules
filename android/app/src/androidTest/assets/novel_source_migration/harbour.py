"""Two temporary rule sources. Only upstream HTML transport is supplied by the fixture."""
import json
from pathlib import Path
from engine import source_mgr
from engine.fetcher import Fetcher
from engine.search_service import toc_cache_key
from server import state


class Harbour:
    def __init__(self, run, title):
        self.title = title
        self.roots = {edition: f"https://{edition}.example/{run}/" for edition in ("old", "new")}
        self.rules = []
        self.revision = "preview"
        for edition, url in self.roots.items():
            uid = f"{edition}-{run}"
            rule = dict(uid=uid, bookSourceName=uid, bookSourceUrl=url,
                        ruleBookInfo={"name": "h1@text"},
                        ruleToc={"chapterList": "li", "chapterName": "a@text", "chapterUrl": "a@href"},
                        ruleContent={"content": "article@text"})
            path = Path(source_mgr.SOURCES_DIR, uid + ".json")
            with path.open("x", encoding="utf-8") as output:
                json.dump(rule, output)
            self.rules.append((path, rule, url))

        self.original = Fetcher.get
        def get(fetcher, url, **options):
            for edition, root in self.roots.items():
                if url.startswith(root):
                    return self.page(edition, url[len(root):])
            return self.original(fetcher, url, **options)
        Fetcher.get = get

    def page(self, edition, path):
        rows = [("preface", "港口序言"), ("one", "第一章 出航"), ("berth", "第二章 靠岸")]
        if edition == "new":
            if self.revision == "preview":
                rows = [(f"note{i}", f"测站附录{i}") for i in range(21)] + rows
            elif self.revision == "removed":
                rows.pop()
            else:
                rows.insert(0, ("revision", "修订说明"))
        if not path:
            name = self.title if edition == "new" else self.title + "（初版）"
            links = "".join(f'<li><a href="{key}">{label}</a></li>' for key, label in rows)
            return f"<h1>{name}</h1><ul>{links}</ul>"
        label = dict(rows)[path]
        body = "".join(f"<p>{edition} · {label} · 沿岸潮位观测记录 {i}。</p>" for i in range(120))
        return f"<article>{body}</article>"

    def expire_new_catalog(self):
        _, rule, url = self.rules[-1]
        with state._toc_lock:
            state._toc_cache[toc_cache_key(rule, url)]["ts"] = 0

    def close(self):
        Fetcher.get = self.original
        with state._toc_lock:
            for path, rule, url in self.rules:
                path.unlink(missing_ok=True)
                state._toc_cache.pop(toc_cache_key(rule, url), None)
            state._toc_cache_save()
