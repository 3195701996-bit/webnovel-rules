"""Exercise both sides of the pairing against canonical local paragraphs and real #127 media."""
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest

from engine.app_utils import cache_key_of
from novel_reader_controls import reveal_reader_tools
from test_audiobooks import SAMPLES, commit, stage

TEXT = '第一章 港口\n潮汐退去。\n同文。\n同文。\n第二章 外海\n航标亮起。'
VTT = 'WEBVTT\n\n00:00.500 --> 00:02.500\n潮汐退去。\n\np:3\n00:03.000 --> 00:07.000\n同文。'


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, state
    client = app.test_client()
    for module in (novel_api, state):
        monkeypatch.setattr(module, 'BOOKS_DIR', str(tmp_path / 'books'))
    monkeypatch.setattr(state, 'DATA_DIR', str(tmp_path))
    key = client.post('/api/books/import?filename=海港.txt', data=TEXT.encode()).json['key']
    directory = tmp_path / 'books' / key
    chapter = json.loads((directory / '_state.json').read_text())['chapters'][0]['url']
    return client, key, chapter, directory


def add_track(client, name):
    return commit(client, stage(client, name, (SAMPLES / name).read_bytes()).json['token']).json['book']['id']


def test_verified_pairs_follow_reorder_reject_wrong_text_and_stale_writers(library):
    client, key, url, directory = library
    api = '/api/books/' + key + '/audio-pair'
    query = {'chapter_url': url}
    initial = client.get(api, query_string=query).json
    assert initial['status'] == 'unpaired' and initial['paragraphs'][2]['text'] == '同文。'
    track = add_track(client, 'harbour.mp3')
    body = {k: initial[k] for k in ('edition', 'version', 'revision')}
    body.update(track_id=track, vtt=VTT)
    def save(payload):
        return client.put(api, query_string=query, json=payload)
    for wrong in [dict(edition='other'),dict(revision='old'),dict(track_id='0'*64)]:
        assert save(body | wrong).status_code == 409
    for wrong in [VTT.replace('p:3\n',''), VTT.replace('03.000','01.000'),
                  VTT.replace('07.000','10.000'),VTT.replace('潮汐退去。','另一版。')]:
        assert save(body | dict(vtt=wrong)).status_code == 400
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: save(body).status_code, range(2))) == [200,409]
    saved = client.get(api, query_string=query).json
    assert saved['pair']['cues'] == [dict(paragraph=0,text='潮汐退去。',start_ms=500,end_ms=2500),
                                     dict(paragraph=2,text='同文。',start_ms=3000,end_ms=7000)]
    state_file = directory / '_state.json'
    data = json.loads(state_file.read_text())
    data['chapters'].reverse()
    state_file.write_text(json.dumps(data))
    assert client.get(api,query_string=query).json == saved | dict(index=2)
    assert client.get(api,query_string={'chapter_url':data['chapters'][0]['url']}).json['status'] == 'unpaired'
    other = add_track(client, 'harbour.m4b')
    newer = save(body | dict(version=saved['version'],track_id=other)).json
    assert newer['pair']['track_id'] == other
    assert len(list((directory.parent.parent / 'audiobooks/media').iterdir())) == 2
    (directory / (cache_key_of(url)+'.cache')).write_text('改版正文。')
    assert client.get(api,query_string=query).json['status'] == 'text_conflict'
    old = dict(edition=initial['edition'],version=saved['version'])
    assert client.delete(api,query_string=query,json=old).status_code == 409
    result = client.delete(api,query_string=query,json=old | dict(version=newer['version'])).json
    assert result['status'] == 'unpaired' and result['version'] != ''
    data['chapters'].append(data['chapters'][-1])
    state_file.write_text(json.dumps(data))
    assert client.get(api,query_string=query).status_code == 409


def test_browser_manual_vtt_play_jump_replace_and_reopen(library, reader_browser):
    from playwright.sync_api import expect
    client, key, url, directory = library
    second_track = add_track(client, 'harbour.m4b')
    base, page = reader_browser
    errors = []
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto(base + '/reader/' + key + '?ch=1')
    expect(page.locator('#paper')).to_contain_text('潮汐退去。')
    reveal_reader_tools(page)
    page.locator('#speech-open').click()
    page.get_by_role('button',name='配对本地音轨').click()
    page.get_by_text('导入本地音频',exact=True).click()
    page.locator('#upload').set_input_files(SAMPLES / 'harbour.mp3')
    page.get_by_role('button',name='确认导入音轨').click()
    expect(page.locator('#message')).to_contain_text('已选中音轨')
    page.locator('#start').fill('500')
    page.locator('#audio').evaluate('(a) => {a.currentTime = 2.5}')
    page.locator('#mark-end').click()
    expect(page.locator('#end')).to_have_value('2500')
    page.locator('#mark').click()
    page.locator('#save').click()
    expect(page.locator('#message')).to_have_text('配对已保存。')
    page.locator('#edit summary').first.click()
    page.get_by_text('导入 WebVTT 时标',exact=True).click()
    page.locator('#vtt-file').set_input_files({'name':'潮汐.vtt','mimeType':'text/vtt','buffer':VTT.encode()})
    page.locator('#vtt-save').click()
    expect(page.locator('#lines li').nth(2)).to_contain_text('7.000 秒')
    page.reload()
    expect(page.locator('#message')).to_contain_text('已载入本章配对')
    page.locator('#play').click()
    page.wait_for_function("document.querySelector('audio').currentTime > .6 && !document.querySelector('audio').paused")
    expect(page.locator('[aria-current="location"]')).to_contain_text('潮汐退去。')
    page.locator('#next').click()
    expect(page.locator('#lines li').nth(2).locator('button')).to_have_attribute('aria-current','location')
    page.locator('#play').click()
    if folder := os.getenv('WR_AUDIO_PAIR_SCREENSHOTS'):
        page.screenshot(path=Path(folder) / '桌面配对跳段.png')
    page.locator('#prev').click()
    expect(page.locator('[aria-current="location"]')).to_contain_text('潮汐退去。')
    page.locator('#audio').evaluate('(a) => {a.currentTime = 2.7}')
    expect(page.locator('#lines [aria-current]')).to_have_count(0)
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.locator('#next').click()
    if folder:
        page.screenshot(path=Path(folder) / '窄屏配对跳段.png')
    page.locator('#tracks').select_option(second_track)
    page.locator('#edit summary').first.click()
    page.get_by_text('导入 WebVTT 时标',exact=True).click()
    page.locator('#vtt').fill(VTT)
    page.locator('#vtt-save').click()
    expect(page.locator('#message')).to_have_text('配对已保存。')
    page.reload()
    expect(page.locator('#tracks')).to_have_value(second_track)
    expect(page.locator('#audio')).to_have_attribute('src',f'/api/audiobooks/{second_track}/audio')
    page.locator('#remove').click()
    expect(page.locator('#message')).to_contain_text('已撤销')
    page.get_by_role('link',name='返回本章').click()
    expect(page.locator('#paper')).to_contain_text('潮汐退去。')
    assert not errors


def test_cached_source_edition_missing_track_and_duplicate_quotes(library):
    client, key, url, directory = library
    # An ordinary downloaded novel has its own source identity, without a local_import.
    state_file = directory / '_state.json'
    saved = json.loads(state_file.read_bytes())
    del saved['local_import']
    saved['book'].update(source_uid='survey', book_url='https://example.org/survey')
    state_file.write_text(json.dumps(saved))
    api = f'/api/books/{key}/audio-pair'
    qs = {'chapter_url':url}
    model = client.get(api,query_string=qs).json
    track = add_track(client, 'harbour.mp3')
    fields = dict(edition=model['edition'],revision=model['revision'],version='',track_id=track)
    first = dict(paragraph=2,text='同文。',start_ms=200,end_ms=1000)
    assert client.put(api,query_string=qs,json=fields | dict(cues=[first | dict(text='错文。')])).status_code == 409
    result = client.put(api,query_string=qs,json=fields | dict(cues=[first]))
    assert result.status_code == 200 and result.json['pair']['cues'] == [first]
    media, = (directory.parent.parent / 'audiobooks/media').iterdir()
    media.unlink()
    assert client.get(api,query_string=qs).json['status'] == 'missing_track'
    saved['book']['book_url'] += '-revised'
    state_file.write_text(json.dumps(saved))
    changed = client.get(api,query_string=qs).json
    assert changed['edition'] != model['edition'] and changed['status'] == 'text_conflict'


def test_open_reader_detects_changed_version_before_playback(library, reader_browser):
    from playwright.sync_api import expect
    from urllib.parse import urlencode
    client, key, url, directory = library
    api = f'/api/books/{key}/audio-pair'
    query = {'chapter_url':url}
    original = client.get(api, query_string=query).json
    track = add_track(client, 'harbour.mp3')
    fields = {k:original[k] for k in ('edition','revision','version')}
    assert client.put(api, query_string=query, json=fields | dict(vtt=VTT,track_id=track)).status_code == 200
    base, page = reader_browser
    route = base + '/novel-audio-pair?' + urlencode(dict(key=key,chapter_url=url,revision=original['revision']))
    page.goto(route)
    expect(page.locator('#message')).to_contain_text('已载入')
    (directory / (cache_key_of(url)+'.cache')).write_text('新版第一次调查。')
    page.locator('#play').click()
    expect(page.locator('#message')).to_contain_text('已变化')
    assert page.locator('#audio').evaluate('a => a.paused')
    expect(page.locator('#play')).to_be_disabled()
    page.reload()
    expect(page.locator('#workspace')).to_be_hidden()
    page.locator('#reload').click()
    expect(page.locator('#lines')).to_contain_text('新版第一次调查。')
    expect(page.locator('#message')).to_contain_text('重新标时')
