'use strict';
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');

const html = readFileSync('templates/manga_reader.html', 'utf8');
const functions = ['setReadingCatalog', 'restoreProgress', 'updateUnreadNavigation'].map(name =>
  html.match(new RegExp('(?:async )?function ' + name + '\\([^)]*\\) \\{[\\s\\S]*?\\n\\}'))[0]);
const volumes = [{id:'v1', name:'第1卷'}, {id:'v2', name:'第2卷'}];
const chapters = Array.from({length:31}, (_, i) => ({
  id:'c' + (i + 1), name:'第' + (i + 1) + '话', group:i < 18 ? '篇一' : '篇二',
}));
const readIds = chapters.filter((_, i) => i < 13 || (i >= 18 && i < 30)).map(row => row.id);

function reader(local = false) {
  const button = {}, status = {}, jumps = [];
  const context = vm.createContext({
    reserveReader:null, SOURCE:'copymanga_web', CID:'sample', historyComicId:'', LOCAL_CATALOG:local,
    IDENTITY_SOURCE:s => s === 'copymanga_web' ? 'copymanga' : s,
    document:{getElementById:id => id === 'next-unread' ? button : status}, window:{},
    chapters:[], chIdx:0, chapterChosen:false, readSetAvailable:false, readChapterIds:new Set(),
    _resume:null, _fallbackChIdx:null, _histReady:false, _urlChExplicit:true,
    params:new URLSearchParams('pg=1'), clearHistoryLoadError() {}, showHistoryLoadError() {},
    jumpChapter:(i, page) => jumps.push([context.chapters[i].id, page]),
  });
  vm.runInContext(functions.join('\n'), context);
  context.setReadingCatalog({comic_id:'sample', volumes, chapters,
    downloaded:['v1','c14','c18'], partial_downloaded:['c31']});
  return {
    button, status, context,
    async history(rows, ok = true) {
      context.fetch = async url => {
        assert.equal(url, '/api/manga/history?source=copymanga_web&comic_id=sample');
        return {ok, json:async () => ({history:rows, recoverable:!ok})};
      };
      await context.restoreProgress(6);
    },
    next(id) {
      context.chIdx = context.chapters.findIndex(ch => ch.id === id);
      assert.notEqual(context.chIdx, -1);
      context.updateUnreadNavigation();
      if (button.disabled) return null;
      button.onclick();
      return jumps.at(-1);
    },
  };
}

const record = {identity_source:'copymanga', comic_id:'sample', idx:31, read_chapter_ids:readIds};
test('forward gaps follow the displayed volume and chapter order and never wrap', async () => {
  const r = reader();
  await r.history([record]);
  assert.deepEqual(r.next('v1'), ['v2', 1]);
  assert.deepEqual(r.next('v2'), ['c14', 1]);
  assert.deepEqual(r.next('c14'), ['c15', 1]);
  assert.deepEqual(r.next('c18'), ['c31', 1]);
  assert.equal(r.next('c31'), null);
  assert.match(r.status.textContent, /后面没有可读的未读章节/);
});

test('local navigation skips unavailable rows and starts partial chapters at their first available page', async () => {
  const r = reader(true);
  await r.history([record]);
  assert.deepEqual(r.next('v1'), ['c14', 1]);
  assert.deepEqual(r.next('c14'), ['c18', 1]);
  assert.deepEqual(r.next('c18'), ['c31', null]);
  assert.equal(r.next('c31'), null);
});

test('an unconfirmed read set disables only the shortcut; recovery and empty history enable it', async () => {
  for (const [rows, ok] of [
    [[], false], [null, true], [[{...record, comic_id:'other'}], true],
    [[{...record, read_chapter_ids:null}], true],
  ]) {
    const r = reader();
    await r.history(rows, ok);
    assert.equal(r.next('v1'), null);
    assert.match(r.status.textContent, /记录暂不可用/);
    await r.history([]);
    assert.deepEqual(r.next('v1'), ['v2', 1]);
    assert.equal(r.status.textContent, '');
  }
});

test('a known empty ID set ignores the last position and uses the canonical comic ID', async () => {
  const r = reader();
  r.context.setReadingCatalog({comic_id:'canonical-id', volumes, chapters});
  await r.history([{...record, comic_id:'canonical-id', idx:2, read_chapter_ids:[]}]);
  assert.deepEqual(r.next('v2'), ['c1', 1]);
});

test('only stable IDs count, including old disk IDs; blanks and duplicate current IDs are skipped', async () => {
  const r = reader();
  r.context.setReadingCatalog({chapters:[
    {id:'old-current'}, {id:' '}, {id:'old-current'}, {id:'old-disk-id', name:'同名'},
    {id:'new-id', name:'同名'},
  ]});
  await r.history([{...record, idx:4, read_chapter_ids:['old-disk-id','removed-id']}]);
  assert.deepEqual(r.next('old-current'), ['new-id', 1]);
});
