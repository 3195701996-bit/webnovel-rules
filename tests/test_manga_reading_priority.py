"""Gap 121. Run with pytest -s to print loopback measurements at the PNG commit boundary."""
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from time import monotonic, monotonic_ns, sleep
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from PIL import Image, ImageDraw

from engine.manga import download_manager as dm
from engine.manga import downloader
from engine.manga.base import Chapter, ComicDetails, MangaAdapter

SOURCE = 'survey'
BOOK = 'estuary'
TITLE = '成人测绘班 · 河口外业图册'
# IDs deliberately differ from the chapter numbers displayed to the reader.
IDS = {n: f'plate-{7919 * n:06x}-B' for n in range(1, 65)}
PREFIX = 512
WATCHDOG = 15  # Deadlock diagnostics only. Latency is never a pass/fail threshold.


def page_path(book, chapter, page):
    return f'/{book}/{chapter}/{page:04d}.png'


def page_count(book, chapter):
    return 5 if (book, chapter) == (BOOK, IDS[1]) else 2


@pytest.fixture(scope='module')
def plates():
    pages = {}
    for book, numbers in [(BOOK, IDS), ('levee', [1, 2, 3]), ('harbor', [1, 2, 3])]:
        for n in numbers:
            for page in range(page_count(book, IDS[n])):
                image = Image.new('RGB', (256, 160), '#f7f3de')
                draw = ImageDraw.Draw(image)
                for x in range(8, 250, 16):
                    draw.line((x, 30, x, 150), fill='#c5c7af')
                for y in range(38, 150, 16):
                    draw.line((5, y, 250, y), fill='#c5c7af')
                stations = [(x, 62 + (n * x + page * 19) % 78) for x in range(8, 250, 24)]
                draw.line(stations, fill='#256c81', width=3)
                for x, y in stations:
                    draw.ellipse((x-2, y-2, x+2, y+2), fill='#813f2a')
                draw.text((8, 6), f'Adult survey crew | {book} {n:02d} / {page + 1}', fill='black')
                out = BytesIO()
                image.save(out, 'PNG')
                pages[page_path(book, IDS[n], page)] = out.getvalue()
    assert min(map(len, pages.values())) > PREFIX
    return pages


class Survey(MangaAdapter):
    name = '河口外业测绘室'

    def __init__(self, source, origin):
        super().__init__()
        self.key, self.origin = source, origin
        self.resolved = []

    def comic_info(self, book):
        numbers = IDS if book == BOOK else (1, 2, 3)
        return ComicDetails(book, TITLE, chapters=[Chapter(IDS[n], f'第{n}话') for n in numbers])

    def images(self, book, chapter):
        self.resolved.append((book, chapter))
        return [self.origin + page_path(book, chapter, i) for i in range(page_count(book, chapter))]


@dataclass
class Gate:
    path: str
    release: Event = field(default_factory=Event)


class Replay:
    def __init__(self, plates, root, patch, lanes):
        from app import app
        from server import manga_api

        self.plates = plates
        self.root = root / 'downloads'
        self.requests = Counter()
        self.first_get = {}
        self.writes = {}
        self.saved = {}
        self.gates = {}
        self.arrivals = Queue()
        replay = self

        class Origin(BaseHTTPRequestHandler):
            def do_GET(self):
                replay.requests[self.path] += 1
                replay.first_get.setdefault(self.path, monotonic_ns())
                if self.path not in plates:
                    self.send_error(404)
                    return
                body = plates[self.path]
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body[:PREFIX])
                gate = replay.gates.get(self.path)
                if gate and not gate.release.wait(WATCHDOG):
                    return
                self.wfile.write(body[PREFIX:])

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Origin)
        self.origin = f'http://127.0.0.1:{self.server.server_port}'
        self.http_thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': .02})
        self.manager = dm.DownloadManager(str(root / 'tasks.json')).configure(
            downloads_root=str(self.root), cache_root=str(root / 'cache'),
            state_dir=str(root / 'state'), library_file=str(root / 'library.json'))
        self.adapters = {s: Survey(s, self.origin) for s in (SOURCE, 'independent')}
        self.manager._adapter_pool = self.adapters
        self.client = app.test_client()
        patch.setattr(manga_api, '_manga_dl', self.manager)
        patch.setattr(dm, '_ensure_adapters', lambda: None)
        patch.setattr(dm, 'images_resolver', None)
        patch.setattr(dm, 'library_change_hook', None)
        patch.setenv('WR_MANGA_DL_CONCURRENCY', str(lanes))
        patch.setenv('WR_MANGA_DL_INTERVAL', '0')
        # Only the transport is routed to loopback. Validation, cache lookup,
        # task selection, page scheduling and atomic publication are production code.
        patch.setattr(downloader, '_fetch_image_checked_unlimited', self.fetch)
        write = downloader.atomic_write_image

        def observe_write(path, content, **kwargs):
            write(path, content, **kwargs)
            at = monotonic_ns()
            _, book, chapter, filename = Path(path).relative_to(self.root).parts
            name = page_path(book, chapter, int(Path(filename).stem))
            assert Path(path).read_bytes() == plates[name], name
            self.writes.setdefault(name, at)
            if name in self.saved:
                self.saved[name].set()

        patch.setattr(downloader, 'atomic_write_image', observe_write)
        self.http_thread.start()

    def fetch(self, url, headers, timeout, **kwargs):
        path = urlsplit(url).path
        assert url == self.origin + path and path in self.plates, url
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=WATCHDOG)
        try:
            conn.request('GET', path, headers=headers)
            response = conn.getresponse()
            prefix = response.read(PREFIX)
            gate = self.gates.get(path)
            if gate and not gate.release.is_set():
                assert prefix == self.plates[path][:PREFIX]
                self.arrivals.put(gate)  # The client has received these bytes; the tail is held.
            return SimpleNamespace(status_code=response.status, headers=response.headers,
                                   content=prefix + response.read())
        finally:
            conn.close()

    def hold(self, chapter, page=1):
        path = page_path(BOOK, chapter, page)
        self.gates[path] = Gate(path)
        self.saved[path] = Event()

    @contextmanager
    def mid_page(self):
        gate = self.arrivals.get(timeout=WATCHDOG)
        try:
            yield gate.path
        finally:
            gate.release.set()

    def start(self, book=BOOK, selection=None, source=SOURCE):
        key, _ = self.manager.start(source, book, TITLE, chapters=selection)
        return key

    def hint(self, chapter, successor=None, book=BOOK, source=SOURCE, position=None):
        data = {'chapter_id': chapter}
        if successor is not None:
            data['next_id'] = successor
        if position is not None:
            data['reader_position'] = position
        response = self.client.post(f'/api/manga/{source}/{book}/download/reading-priority', json=data)
        assert response.status_code == 200, f'reading-priority returned HTTP {response.status_code}'
        applied = response.get_json()['applied']
        assert type(applied) is bool
        return applied

    def wait(self, key=None):
        deadline = monotonic() + WATCHDOG
        while monotonic() < deadline:
            with self.manager._lock:
                active = self.manager._worker_alive | {
                    k for k, t in self.manager._tasks.items() if t['status'] == 'queued'}
            if not active or (key is not None and key not in active):
                return
            sleep(.005)
        pytest.fail(f'workers did not drain: {self.manager.all_tasks()}')

    def verify(self, key, chapters, interrupted=()):
        source, book = key.split(':')
        expected = {page_path(book, c, p) for c in chapters for p in range(page_count(book, c))}
        assert self.manager.status(key)['status'] == 'done', self.manager.status(key)
        assert self.manager.status(key)['images_done'] == len(expected)
        actual = {'/' + p.relative_to(self.root / source).as_posix(): p
                  for p in (self.root / source / book).rglob('*.png')}
        assert actual.keys() == expected
        for path, file in actual.items():
            assert file.read_bytes() == self.plates[path], path
        counts = {p: n for p, n in self.requests.items() if p.startswith(f'/{book}/')}
        assert counts == {path: 1 + (path in interrupted) for path in expected}, 'unexpected image GET count'


@pytest.fixture
def replay(tmp_path, plates, monkeypatch):
    @contextmanager
    def run(name, lanes=1):
        with monkeypatch.context() as patch:
            root = tmp_path / name
            root.mkdir()
            r = Replay(plates, root, patch, lanes)
            try:
                yield r
            finally:
                for gate in r.gates.values():
                    gate.release.set()
                try:
                    r.wait()
                finally:
                    r.server.shutdown()
                    r.http_thread.join()
                    r.server.server_close()
    return run


def test_first_complete_target_after_jump(replay):
    results = {}
    for mode in ('baseline', 'priority'):
        with replay(mode) as r:
            r.hold(IDS[1])
            key = r.start()
            with r.mid_page() as pending:
                assert pending == page_path(BOOK, IDS[1], 1)
                first = page_path(BOOK, IDS[1], 0)
                first_file = r.root / SOURCE / first.lstrip('/')
                assert first_file.read_bytes() == r.plates[first]
                before = first_file.stat()
                assert not (r.root / SOURCE / pending.lstrip('/')).exists()
                jump = monotonic_ns()
                if mode == 'priority':
                    assert r.hint(IDS[60], IDS[61])
            r.wait()
            r.verify(key, IDS.values())
            after = first_file.stat()
            assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
            retained = before.st_size + PREFIX
            completed = [max(r.writes[page_path(BOOK, IDS[n], p)] for p in (0, 1)) for n in (60, 61)]
            assert jump < completed[0] < completed[1]
            if mode == 'priority':
                # The two requested chapters can overtake the unfinished ordinary
                # chapter. Its three unstarted pages remain available to resume.
                assert r.writes[pending] < r.first_get[page_path(BOOK, IDS[60], 0)]
                assert completed[1] < r.first_get[page_path(BOOK, IDS[1], 2)]
            ranks = tuple(sum(jump < at <= end for at in r.writes.values()) for end in completed)
            elapsed = (completed[0] - jump) / 1e6
            print(f'\n{mode}: ch60={elapsed:.3f} ms, commits since jump to ch60/61={ranks}, '
                  f'retained={retained} B ({before.st_size} on disk + {PREFIX} in flight), '
                  f'GETs={sum(r.requests.values())}, duplicate GETs=0')
            results[mode] = ranks
    assert all(p < b for p, b in zip(results['priority'], results['baseline']))


def test_jump_drains_both_started_responses(replay):
    with replay('two-lanes', lanes=2) as r:
        r.hold(IDS[1], 0)
        r.hold(IDS[1], 1)
        selection = [IDS[n] for n in (1, 2, 60, 61)]
        key = r.start(selection=selection)
        with r.mid_page() as left, r.mid_page() as right:
            assert {left, right} == {page_path(BOOK, IDS[1], p) for p in (0, 1)}
            assert r.hint(IDS[60], IDS[61])
            r.gates[left].release.set()
            assert r.saved[left].wait(WATCHDOG)
            assert not r.saved[right].is_set()
        r.wait()
        r.verify(key, selection)
        first_target_get = min(r.first_get[page_path(BOOK, IDS[60], p)] for p in (0, 1))
        assert max(r.writes[left], r.writes[right]) < first_target_get
        assert first_target_get < r.first_get[page_path(BOOK, IDS[1], 2)]
        print(f'\ntwo lanes: retained both in-flight prefixes ({2 * PREFIX} B), duplicate GETs=0')


def test_selection_latest_jump_and_state_only_no_task(replay):
    with replay('selection') as r:
        assert not r.hint(IDS[64])
        assert not r.manager.all_tasks() and not r.requests and not r.root.exists()
        selected_ids = [IDS[n] for n in (1, 2, 3, 42, 60, 64)]
        selection = [*selected_ids[:-1], {'id': IDS[64], 'name': '第64话'}]
        r.hold(IDS[1])
        key = r.start(selection=selection)
        with r.mid_page():
            state = deepcopy(r.manager.all_tasks())
            requests = r.requests.copy()
            writes = r.writes.copy()
            assert not r.hint(IDS[60], IDS[61], book='other-edition')
            assert r.manager.all_tasks() == state
            assert not r.hint(IDS[40], IDS[41])  # Both outside the explicit selection.
            assert r.hint(IDS[42], IDS[43])
            assert r.hint(IDS[60], IDS[61])  # The indicated successor was never selected.
            assert r.hint(IDS[64])  # Last chapter supersedes both older hints before release.
            assert r.manager.status(key)['chapters'] == selection
            assert not r.manager.status(key).get('pending_chapters')
            assert set(r.manager.all_tasks()) == {key}
            assert r.requests == requests and r.writes == writes
        r.wait()
        r.verify(key, selected_ids)
        assert {c for _, c in r.adapters[SOURCE].resolved} == set(selected_ids)
        completed = {n: r.writes[page_path(BOOK, IDS[n], 1)] for n in (2, 3, 42, 60, 64)}
        assert completed[64] < completed[2] < completed[3] < completed[42] < completed[60]
        state = deepcopy(r.manager.all_tasks())
        assert not r.hint(IDS[2], IDS[3]) and r.manager.all_tasks() == state


@pytest.mark.parametrize(('control', 'terminal'), [('pause', 'paused'), ('cancel', 'stopped')])
def test_hint_during_and_after_user_stop(replay, control, terminal):
    with replay(control) as r:
        r.hold(IDS[1])
        key = r.start(selection=[IDS[1], IDS[60], IDS[61]])
        with r.mid_page():
            assert r.hint(IDS[60], IDS[61])
            assert getattr(r.manager, control)(key)
            state = deepcopy(r.manager.all_tasks())
            assert not r.hint(IDS[60], IDS[61]) and r.manager.all_tasks() == state
            requests = r.requests.copy()
        r.wait()
        assert r.manager.status(key)['status'] == terminal
        state = deepcopy(r.manager.all_tasks())
        assert not r.hint(IDS[60], IDS[61]) and r.manager.all_tasks() == state
        assert r.requests == requests
        first = page_path(BOOK, IDS[1], 0)
        assert (r.root / SOURCE / first.lstrip('/')).read_bytes() == r.plates[first]


def test_focusing_a_queued_work_preserves_earlier_work(replay):
    with replay('queue') as r:
        r.hold(IDS[1])
        active = r.start(selection=[IDS[1]])
        selection = [IDS[n] for n in (1, 2, 3)]
        with r.mid_page():
            earlier = r.start('levee', selection)
            focused = r.start('harbor', selection)
            before = deepcopy(r.manager.all_tasks())
            assert r.hint(IDS[2], IDS[3], book='harbor')
            assert r.manager.status(focused)['status'] == 'queued'
            for other in (active, earlier):
                assert r.manager.status(other) == before[other]
            assert all(path.startswith(f'/{BOOK}/') for path in r.requests)
        r.wait()
        r.verify(active, [IDS[1]])
        r.verify(earlier, selection)
        r.verify(focused, selection)
        earlier_end = max(at for path, at in r.writes.items() if path.startswith('/levee/'))
        assert earlier_end < min(at for path, at in r.first_get.items() if path.startswith('/harbor/'))
        focused_ends = [path for path in r.writes if path.startswith('/harbor/')
                        and path.endswith('/0001.png')]
        assert focused_ends == [page_path('harbor', IDS[n], 1) for n in (2, 3, 1)]


def test_normal_and_queued_work_under_repeated_jumps(replay):
    with replay('fairness') as r:
        # A reader changes to a distinct unfinished pair at every chapter boundary.
        # Keep the oldest normal chapters out of every hint to expose starvation.
        for chapter in IDS.values():
            r.hold(chapter, page_count(BOOK, chapter) - 1)
        main = r.start()
        served = []
        for high in range(62, 31, -2):
            with r.mid_page() as path:
                served.append(next(n for n, c in IDS.items() if c == path.split('/')[2]))
                if high == 62:
                    enqueued_at = monotonic_ns()
                    queued = r.start('levee', [IDS[2], IDS[3]])
                    assert r.manager.status(queued)['status'] == 'queued'
                    independent = r.start('harbor', [IDS[2]], 'independent')
                    r.wait(independent)
                    r.verify(independent, [IDS[2]])
                assert r.hint(IDS[high], IDS[high+1])
                assert r.manager.status(queued)['chapters'] == [IDS[2], IDS[3]]
        for gate in r.gates.values():
            gate.release.set()
        r.wait()
        r.verify(main, IDS.values())
        r.verify(queued, [IDS[2], IDS[3]])
        assert any(n >= 32 for n in served), served
        oldest = 2
        streak = peak = 0
        for chapter in served[1:]:
            if chapter == oldest:
                oldest += 1
                streak = 0
            else:
                streak += 1
                peak = max(peak, streak)
            assert streak <= 2, f'oldest unfinished chapter {oldest} starved: {served}'
        first_queued_page = min(at for path, at in r.writes.items() if path.startswith('/levee/'))
        main_pages = sum(enqueued_at < at <= first_queued_page for path, at in r.writes.items()
                         if path.startswith(f'/{BOOK}/'))
        print(f'\nfairness: {len(served)} jumps, chapters at gates={served}, max overtakes={peak}, '
              f'same-source queue to first saved page={(first_queued_page - enqueued_at)/1e6:.3f} ms '
              f'({main_pages} main-book writes), independent work finished at the first gate, '
              'duplicate GETs=0')

def test_late_focus_after_resume_and_jump_back_preserves_files_and_fifo(replay):
    sender = "d4b8eab2c1364c90964bab8975153e84"
    with replay("resume-jump-back") as r:
        selection = [IDS[n] for n in (1, 2, 3, 4, 60)]
        r.hold(IDS[1], 1)
        r.hold(IDS[60], 0)
        key = r.start(selection=selection)
        with r.mid_page() as first:
            assert first == page_path(BOOK, IDS[1], 1)
            assert r.hint(IDS[3], position=sender + "/1")
            assert r.manager.pause(key)
            assert not r.hint(IDS[4], position=sender + "/2")
        r.wait()
        assert not (r.root / SOURCE / first.lstrip("/")).exists()
        saved_path = page_path(BOOK, IDS[1], 0)
        saved = r.root / SOURCE / saved_path.lstrip("/")
        saved_time = saved.stat().st_mtime_ns
        assert saved.read_bytes() == r.plates[saved_path]
        r.hold(IDS[1], 1)
        assert r.manager.resume_result(key) == "resumed"
        with r.mid_page() as resumed:
            assert resumed == first
            earlier = r.start("levee", [IDS[1]])
            later = r.start("harbor", [IDS[2]])
            assert r.hint(IDS[60], position=sender + "/4")
            # The client already gave up waiting for the old HTTP request.
            assert not r.hint(IDS[4], position=sender + "/3")
        with r.mid_page() as remote:
            assert remote == page_path(BOOK, IDS[60], 0)
            assert r.hint(IDS[1], position=sender + "/5")
            assert not r.hint(IDS[60], position=sender + "/4")
        r.wait()
        r.verify(key, selection, interrupted=[first])
        r.verify(earlier, [IDS[1]])
        r.verify(later, [IDS[2]])
        assert saved.stat().st_mtime_ns == saved_time
        assert r.writes[remote] < r.writes[page_path(BOOK, IDS[1], 3)] < r.writes[page_path(BOOK, IDS[60], 1)]
        assert max(at for p, at in r.writes.items() if p.startswith("/levee/")) < min(
            at for p, at in r.first_get.items() if p.startswith("/harbor/"))
