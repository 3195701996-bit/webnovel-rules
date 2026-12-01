"""Exact multi-version recovery through the public cache cleaning routes."""
import hashlib
import json
import subprocess
import sys

import test_novel_cleaning_rules as rules_fixture

from engine import cleaning_batches, text_recovery

library = rules_fixture.library


def rewrite(client, base, replacement):
    assert rules_fixture.save(client, base, [rules_fixture.rule('literal', '旧称', replacement)]).status_code == 200
    preview = client.post(base).json
    result = rules_fixture.confirm(client, base, preview)
    assert result.status_code == 200, result.json
    assert result.json['changed']
    return base + '/batches/' + result.json['batch_id']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_two_batches_compare_exact_bytes_across_restart_and_restore(library):
    client, create = library
    base, files = create('charts', bodies=('首段旧称。\r\n余文。\r\n', '另章旧称。'))
    original = [p.read_bytes() for p in files]
    assert client.get(base + '/batches').json['items'] == []
    assert not (files[0].parent / '.reclean-originals').exists()
    first = rewrite(client, base, '甲本')
    middle = [p.read_bytes() for p in files]
    second = rewrite(client, base, '乙本')
    history = client.get(base + '/batches').json['items']
    assert [x['id'] for x in history] == [x.rsplit('/', 1)[1] for x in (second, first)]
    assert [x['chapter_count'] for x in history] == [2, 2]
    rows = client.get(second).json['items']
    ids = [row['id'] for row in rows]
    assert all(row['before_sha256'] == hashlib.sha256(data).hexdigest() and row['after_sha256'] == sha(path)
               for row, data, path in zip(rows, middle, files, strict=True))
    # A fresh interpreter has no cleaner/Flask state to consult.
    script = ('import json,sys; from pathlib import Path; from engine.cleaning_batches import detail; '
              'p=Path(sys.argv[1]); print(json.dumps(detail(p,json.loads((p/"_state.json").read_text())'
              '["chapters"],sys.argv[2])))')
    reopened = subprocess.run([sys.executable, '-c', script, str(files[0].parent), history[1]['id']],
                              capture_output=True, text=True, check=True)
    assert [r['status'] for r in json.loads(reopened.stdout)['items']] == ['conflict'] * 2
    changes = [client.get(batch + '/diff/' + ids[0]).json['change'] for batch in (first, second)]
    assert '旧称' in changes[0]['before'] and '甲本' in changes[0]['after']
    assert '甲本' in changes[1]['before'] and '乙本' in changes[1]['after']
    assert client.post(second + '/restore', json={'ids': [ids[0], 'f' * 64]}).status_code == 409
    edited = b'other local edition\r\n'
    files[1].write_bytes(edited)
    result = client.post(second + '/restore', json={'ids': ids}).json
    assert result['restored'] == 1 and result['txt_rebuilt']
    assert [row['status'] for row in result['items']] == ['already_before', 'conflict']
    assert files[0].read_bytes() == middle[0] and files[1].read_bytes() == edited
    assert client.post(first + '/restore', json={'ids': ids}).json['restored'] == 1
    assert files[0].read_bytes() == original[0] and files[1].read_bytes() == edited
    assert client.get(second + '/diff/' + ids[0]).json['change'] == changes[1]
    assert len(client.get(base + '/recovery').json['items']) == 4


def test_retry_io_and_txt_rebuild_without_duplicate_writes(library, monkeypatch):
    from server import novel_api

    client, create = library
    base, files = create('retry', bodies=('一段旧称。', '二段旧称。'))
    batch = rewrite(client, base, '现称')
    ids = [row['id'] for row in client.get(batch).json['items']]
    write = cleaning_batches.atomic_write_text

    def fail_second(path, *args, **kwargs):
        if path == files[1]:
            raise OSError('模拟存储已满')
        write(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(cleaning_batches, 'atomic_write_text', fail_second)
        partial = client.post(batch + '/restore', json={'ids': ids}).json
        assert partial['restored'] == 1 and partial['items'][1]['status'] == 'failed'
        assert '存储已满' in partial['items'][1]['error']
    with monkeypatch.context() as patch:
        patch.setattr(novel_api, '_rebuild_book_txt_local', lambda *args: (False, '模拟全文重建失败'))
        retried = client.post(batch + '/restore', json={'ids': ids}).json
        assert retried['restored'] == 1 and retried['export_error']
    assert client.get(batch).json['export_pending']
    # A later correction must survive even if the reader only retries the TXT export.
    files[1].write_text('二段现称。')
    final = client.post(batch + '/restore', json={'rebuild_only': True}).json
    assert final['restored'] == 0 and final['txt_rebuilt'] and not final['export_error']
    assert not client.get(batch).json['export_pending']
    assert [p.read_text() for p in files] == ['一段旧称。', '二段现称。']
    assert all(p.read_text() in (files[0].parent / 'book.txt').read_text() for p in files)


def test_crash_after_cache_commit_and_legacy_only_history(library, monkeypatch):
    client, create = library
    base, files = create('crash', bodies=('旧称一。', '旧称二。'))
    legacy = text_recovery.save_cleaned_cache(files[0].parent, files[0].name, '旧称一。', '旧称甲。')
    assert client.get(base + '/batches').json['items'] == []
    assert client.get(base + '/recovery').json['items'][0]['id'] == legacy
    assert rules_fixture.save(client, base, [rules_fixture.rule('literal', '旧称', '新版')]).status_code == 200
    real_mark = cleaning_batches.mark

    def interrupt(db, batch, ident, phase, error=''):
        if phase == 'applied':
            raise OSError('模拟缓存落盘后进程中断')
        real_mark(db, batch, ident, phase, error)

    with monkeypatch.context() as patch:
        patch.setattr(cleaning_batches, 'mark', interrupt)
        assert rules_fixture.confirm(client, base, client.post(base).json).status_code == 503
    batch = base + '/batches/' + client.get(base + '/batches').json['items'][0]['id']
    rows = client.get(batch).json['items']
    assert [r['status'] for r in rows] == ['ready', 'not_applied']
    assert client.post(batch + '/restore', json={'ids': [r['id'] for r in rows]}).json['restored'] == 1
    assert client.get(batch).json['items'][0]['status'] == 'already_before'
    assert files[0].read_text() == '旧称甲。' and files[1].read_text() == '旧称二。'
    assert client.post(base + '/restore', json={'dry_run': False, 'ids': [legacy]}).json['restored'] == 1


def test_catalog_identity_and_corrupt_snapshot_keep_later_data(library):
    client, create = library
    base, files = create('identity', bodies=('旧称一。', '旧称二。'))
    batch = rewrite(client, base, '修订')
    state_path = files[0].parent / '_state.json'
    state = json.loads(state_path.read_text())
    state['chapters'].reverse()
    state_path.write_text(json.dumps(state))
    rows = client.get(batch).json['items']
    assert [r['status'] for r in rows] == ['ready', 'ready']
    # A different URL ending in the very same legacy cache filename cannot inherit the checkpoint.
    state['chapters'][0]['url'] = state['chapters'][0]['url'].replace('://', '/::')
    state_path.write_text(json.dumps(state))
    with cleaning_batches.store(files[0].parent) as db, db:
        db.execute('UPDATE edition SET contents=? WHERE sha=?', (b'damaged', rows[0]['before_sha256']))
    assert client.get(batch + '/diff/' + rows[0]['id']).status_code == 409
    result = client.post(batch + '/restore', json={'ids': [r['id'] for r in rows]}).json
    assert [r['status'] for r in result['items']] == ['failed', 'conflict']
    assert result['restored'] == 0 and all('修订' in p.read_text() for p in files)


def test_incomplete_checkpoint_never_starts_cache_writes(library, monkeypatch):
    client, create = library
    base, paths = create('diskfull', bodies=('旧称一。', '旧称二。', '保留旧称。'))
    assert rules_fixture.save(client, base, [rules_fixture.rule('literal', '旧称', '新称')]).status_code == 200
    preview = client.post(base).json
    keep = [preview['candidates'][-1]['id']]
    save = cleaning_batches._save_edition

    def fail_last(db, text):
        if text == '新称二。':
            raise OSError('模拟快照写入中断')
        return save(db, text)

    with monkeypatch.context() as patch:
        patch.setattr(cleaning_batches, '_save_edition', fail_last)
        assert rules_fixture.confirm(client, base, preview, keep).status_code == 503
    assert client.get(base + '/batches').json['items'] == []
    assert [p.read_text() for p in paths] == ['旧称一。', '旧称二。', '保留旧称。']
    assert rules_fixture.confirm(client, base, preview, keep).json['changed'] == 2
