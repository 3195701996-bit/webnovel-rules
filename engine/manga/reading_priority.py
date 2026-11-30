"""Process-local scheduling within one user-selected manga download."""
from collections import Counter, OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass


class ReadingOrder:
    """Prefer the reader's exact chapter and successor, with bounded overtaking."""

    def __init__(self, chapters):
        self.pending = OrderedDict()
        for chapter in chapters:
            self.pending.setdefault(chapter["id"], chapter)
        self.scope = frozenset(self.pending)
        self.window = ()
        self.overtakes = 0
        self.protected = False

    def focus(self, current, following):
        if current not in self.scope:
            self.window = ()
            return False
        self.window = tuple(cid for cid in (current, following) if cid in self.pending)
        return bool(self.window)

    def peek(self, exclude=None):
        if self.overtakes < 2:
            for cid in self.window:
                if cid != exclude and cid in self.pending:
                    return cid
        return next((cid for cid in self.pending if cid != exclude), None)

    def begin(self):
        cid = self.peek()
        if cid is None:
            return None
        oldest = next(iter(self.pending))
        self.protected = self.overtakes >= 2
        if cid != oldest:
            self.overtakes += 1
        return self.pending[cid]

    def should_yield(self, current):
        return (not self.protected and self.overtakes < 2 and
                any(cid in self.pending for cid in self.window) and
                self.peek() != current)

    def finish(self, cid):
        if cid == next(iter(self.pending)):
            self.overtakes = 0
        del self.pending[cid]


@dataclass
class ChapterPages:
    images: list
    offset: int = 0
    successful: int = 0
    bad: int = 0


def transfer_slice(fetch, pages, workers, should_yield):
    """Drain started transfers when focus changes; keep the exact next page offset."""
    counts = Counter()
    outstanding = set()
    stopping = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while outstanding or pages.offset < len(pages.images):
            if not stopping:
                stopping = should_yield()
            while not stopping and len(outstanding) < workers and pages.offset < len(pages.images):
                index = pages.offset
                outstanding.add(pool.submit(fetch, (index, pages.images[index])))
                pages.offset += 1
            if not outstanding:
                break
            completed, outstanding = wait(outstanding, return_when=FIRST_COMPLETED)
            for future in completed:
                result = future.result()
                counts[result] += 1
                if result in (2, -2):
                    stopping = True
    pages.successful += counts[1]
    pages.bad += counts[-1]
    return counts
