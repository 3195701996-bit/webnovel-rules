import hashlib
import json
import os
from pathlib import Path
from time import monotonic
from urllib.parse import urlencode

import pytest

from engine import audio_alignment as alignment
from test_audiobooks import commit, stage
import test_novel_audio_pair as pair_fixtures

library = pair_fixtures.library


LINES = [
    "The harbor lights are shining across the quiet water.",
    "The brass bell rings twice.",
    "The clouds gather above the old stone bridge.",
    "The brass bell rings twice.",
    "We fold the blue map and return to the lighthouse.",
]
TITLE = "测绘录音校对"


def test_ordered_suggestions_reclaim_repeated_boundaries_and_leave_omission_blank():
    words = []
    truth = [(500, 1500), (2000, 3000), None, (9000, 10000), (11000, 13000)]
    for text, interval in zip(LINES, truth):
        if not interval:
            continue
        tokens = text.split()
        begin, end = interval
        for i, token in enumerate(tokens):
            step = (end - begin) / len(tokens)
            words.append(dict(text=token, start_ms=round(begin+i*step),
                              end_ms=round(begin+(i+1)*step), confidence=.96))
    rows = alignment.suggest([dict(paragraph=i, text=line) for i, line in enumerate(LINES)], words)
    assert [(r['start_ms'], r['end_ms']) if 'start_ms' in r else None for r in rows] == truth
    assert [bool(r['reason']) for r in rows] == [False, True, True, True, False]
    assert alignment.units('海圖，ＡＢＣ 123！') == ['海', '图', 'abc', '123']


def test_only_confirmed_pair_can_be_undone_and_newer_manual_edits_win(library):
    from test_novel_audio_pair import add_track

    client, key, url, _ = library
    api = '/api/books/' + key + '/audio-pair?' + urlencode({'chapter_url':url})
    page = client.get(api).json
    track = add_track(client, 'harbour.mp3')
    cue = dict(**page['paragraphs'][0], start_ms=100, end_ms=500)

    def body(current, **extra):
        return {k:current[k] for k in ('edition', 'revision', 'version')} | dict(track_id=track) | extra

    assert not page['can_undo_draft']
    old = client.put(api, json=body(page, cues=[cue])).json
    new = client.put(api, json=body(old, cues=[cue | dict(end_ms=900)], reviewed_draft=True)).json
    assert client.get(api).json['can_undo_draft']
    restored = client.patch(api, json=body(new, action='undo_draft')).json
    assert restored['pair'] == old['pair'] and not restored['can_undo_draft']
    again = client.put(api, json=body(restored, cues=[cue], reviewed_draft=True)).json
    manual = client.put(api, json=body(again, cues=[cue | dict(start_ms=200)])).json
    assert not manual['can_undo_draft'] and client.patch(api, json=body(again, action='undo_draft')).status_code == 409
    assert client.get(api).json == manual


def test_generation_is_read_only_and_fails_closed_without_local_model(library, monkeypatch):
    from test_novel_audio_pair import add_track

    client, key, url, _ = library
    query = urlencode({'chapter_url':url})
    api = '/api/books/' + key + '/audio-pair'
    page = client.get(api+'?'+query).json
    track = add_track(client, 'harbour.mp3')
    data = dict(edition=page['edition'], revision=page['revision'], track_id=track, start_ms=0, end_ms=1000)
    monkeypatch.setenv('WR_AUDIO_ALIGN_MODEL', str(library[3] / 'no-model'))
    for change, status in [({},503), ({'track_id':'unknown'},409), ({'revision':'stale'},409),
                           ({'start_ms':False},400), ({'end_ms':20000000},400)]:
        assert client.post(api+'/draft?'+query,json=data | change).status_code == status
    assert client.get(api+'?'+query).json == page


def test_desktop_actual_recording_review(library, reader_browser):
    from playwright.sync_api import expect
    sample = os.environ.get('WR_AUDIO_ALIGN_QA')
    if not sample or not alignment.model_directory():
        pytest.skip('需要本地语音模型及自制录音，见录音草稿验收说明')
    folder = Path(sample)
    source = folder / 'survey.mp3'
    original = source.read_bytes()
    source_text = (folder/(TITLE+'.txt')).read_text(encoding='utf-8')
    client, _, _, old_dir = library
    key = client.post('/api/books/import?filename='+TITLE+'.txt', data=source_text.encode()).json['key']
    url = json.loads((old_dir.parent / key / '_state.json').read_text())['chapters'][0]['url']
    track = commit(client, stage(client,'survey.mp3',original).json['token']).json['book']
    base, browser = reader_browser
    browser.goto(base+'/novel-audio-pair?'+urlencode({'key':key,'chapter_url':url}))
    browser.locator('#tracks').select_option(track['id'])
    browser.locator('#alignment > summary').click()
    truth = json.loads((folder/'bounds.json').read_text())
    # Run the existing manual controls at normal playback speed. The operator here is
    # scripted and knows the true boundaries; this measures interactions, not human effort.
    manual_started = monotonic()
    browser.locator('#edit').evaluate("el => el.open = true")
    browser.locator('#audio').evaluate("el => el.play()")
    for paragraph, (left, right) in zip((0,1,3,4), truth):
        browser.locator('#paragraph').select_option(str(paragraph))
        browser.wait_for_function("ms => audio.currentTime * 1000 >= ms", arg=left)
        browser.locator('#mark-start').click()
        browser.wait_for_function("ms => audio.currentTime * 1000 >= ms", arg=right)
        browser.locator('#mark-end').click()
        browser.locator('#mark').click()
    browser.locator('#save').click()
    expect(browser.locator('#message')).to_have_text('配对已保存。')
    manual_time = monotonic()-manual_started
    api = '/api/books/'+key+'/audio-pair?'+urlencode({'chapter_url':url})
    manual = client.get(api).json['pair']
    assert len(manual['cues']) == 4
    manual_errors = [[c['start_ms']-a, c['end_ms']-b] for c,(a,b) in zip(manual['cues'],truth)]
    browser.locator('#alignment').evaluate("el => el.open = true")
    started = monotonic()
    browser.locator('#draft-generate').click()
    expect(browser.locator('#draft-rows li')).to_have_count(5, timeout=180000)
    generation = monotonic()-started
    api = '/api/books/'+key+'/audio-pair?'+urlencode({'chapter_url':url})
    assert client.get(api).json['pair'] == manual
    with browser.expect_download() as download:
        browser.locator('#draft-export').click()
    download.value.save_as(folder/'alignment.json')
    draft = json.loads((folder/'alignment.json').read_text())
    truth = json.loads((folder/'bounds.json').read_text())
    assert draft['track_id'] == hashlib.sha256(original).hexdigest() and draft['rows'][2].get('start_ms') is None
    assert all('重复' in draft['rows'][i]['reason'] for i in (1,3))
    boundary = [[r['start_ms']-a,r['end_ms']-b] for r,(a,b) in zip(
        [r for r in draft['rows'] if r.get('start_ms') is not None],truth)]
    assert max(abs(v) for pair in boundary for v in pair) < 300
    # A second session opens the exchanged file and must explicitly review uncertain rows.
    browser.reload()
    browser.locator('#alignment > summary').click()
    browser.locator('#draft-file').set_input_files(folder/'alignment.json')
    expect(browser.locator('#draft-apply')).to_be_disabled()
    browser.evaluate("""() => {
        window.qaParagraphScrolls = 0;
        for (const button of document.querySelectorAll('#lines button')) {
            const scroll = button.scrollIntoView.bind(button);
            button.scrollIntoView = (...args) => { window.qaParagraphScrolls++; scroll(...args); };
        }
    }""")
    reviewed = monotonic()
    for i in (0,1,2,3,4):
        row = browser.locator('#draft-rows li').nth(i)
        if draft['rows'][i]['reason'] and draft['rows'][i].get('start_ms') is not None:
            row.locator('button').click()
            browser.wait_for_function('!audio.paused')
            browser.wait_for_function('audio.paused', timeout=8000)
        row.locator('select').select_option('skip' if i == 2 else 'include')
    row = browser.locator('#draft-rows li').nth(3)
    assert browser.evaluate('window.qaParagraphScrolls') == 0
    row.locator('input').first.fill(str(truth[2][0]))
    browser.locator('#draft-apply').click()
    expect(browser.locator('#message')).to_contain_text('已保存核对后的配对')
    review_time = monotonic()-reviewed
    browser.reload()
    browser.locator('#lines li button').nth(3).click()
    browser.locator('#play').click()
    browser.wait_for_function('range => !audio.paused && audio.currentTime*1000 >= range[0] && audio.currentTime*1000 < range[1]', arg=truth[2])
    browser.locator('#alignment > summary').click()
    browser.locator('#draft-undo').click()
    expect(browser.locator('#message')).to_contain_text('已恢复')
    assert client.get(api).json['pair'] == manual and source.read_bytes() == original
    (folder/'desktop-results.json').write_text(json.dumps(dict(generation_s=generation,
        review_s=review_time,manual_s=manual_time,manual_errors_ms=manual_errors,errors_ms=boundary,review_rows=sum(bool(r['reason']) for r in draft['rows']),
        corrections_over_150ms=sum(max(abs(a),abs(b)) > 150 for a,b in boundary),
        source_sha256=track['id']), indent=2))


def test_same_size_replacement_does_not_claim_a_reviewed_draft(library):
    from server import audiobooks
    from test_novel_audio_pair import add_track

    client, key, url, _ = library
    api = '/api/books/'+key+'/audio-pair?'+urlencode({'chapter_url':url})
    page = client.get(api).json
    track = add_track(client, 'harbour.mp3')
    raw = audiobooks.blob(audiobooks.saved(track)['blob'])
    alignment.verify_track(raw, track)
    with raw.open('r+b') as stream:
        stream.seek(-1, 2)
        last = stream.read(1)[0]
        stream.seek(-1, 2)
        stream.write(bytes([last ^ 1]))
    response = client.put(api, json=dict(edition=page['edition'], revision=page['revision'],
        version=page['version'], track_id=track, reviewed_draft=True,
        cues=[dict(**page['paragraphs'][0], start_ms=100, end_ms=600)]))
    assert response.status_code == 409 and '录音内容已变化' in response.json['error']
    assert client.get(api).json == page
