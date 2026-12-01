'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {makeNovelJumpHistory} = require('../../static/js/novel_jump_history');

function point(index, paragraph, offset) {
  return {index, url:'local:survey/' + index, title:'测绘记录 ' + index,
    revision:'edition-' + index, paragraph, offset, inset:12};
}

const a = point(1, 2, 48);
const b = point(2, 7, 120);
const c = point(3, 4, 32);

test('jumps, direct selection and replay share one cursor', () => {
  const history = makeNovelJumpHistory();
  assert.equal(history.cursor, -1);
  history.commit(a, b, b);
  history.commit(b, c, c);
  assert.deepEqual(history.entries, [a, b, c]);
  for (const i of [1, 0, 2, 1, 1]) {
    history.commit(history.entries[history.cursor], history.entries[i], history.entries[i], i);
    assert.equal(history.cursor, i);
    assert.deepEqual(history.entries, [a, b, c]);
  }
  history.commit(b, a, a);
  assert.deepEqual(history.entries, [a, b, a]);
  assert.equal(history.cursor, 2);
  history.clear();
  assert.equal(history.cursor, -1);
  assert.deepEqual(history.entries, []);
});

test('56 points retain positions 7 through 56 for backward and forward traversal', () => {
  const history = makeNovelJumpHistory();
  const points = Array.from({length:56}, (_, i) => point(i + 1, 0, 0));
  for (let i = 1; i < points.length; i++) {
    history.commit(points[i - 1], points[i], points[i]);
    assert.equal(history.entries.length, Math.min(i + 1, 50));
    assert.equal(history.cursor, history.entries.length - 1);
  }
  const retained = points.slice(6);
  assert.deepEqual(history.entries, retained);

  function step(delta) {
    const i = history.cursor + delta;
    history.commit(history.entries[history.cursor], history.entries[i], history.entries[i], i);
  }
  for (let i = 48; i >= 0; i--) {
    step(-1);
    assert.equal(history.cursor, i);
    assert.equal(history.entries[i], retained[i]);
  }
  step(-1);
  assert.equal(history.cursor, 0);
  for (let i = 1; i < 50; i++) {
    step(1);
    assert.equal(history.cursor, i);
    assert.equal(history.entries[i], retained[i]);
  }
  step(1);
  assert.equal(history.cursor, 49);
  assert.deepEqual(history.entries, retained);

  step(-1);
  const branch = point(57, 0, 0);
  history.commit(retained[48], branch, branch);
  assert.deepEqual(history.entries, [...retained.slice(0, -1), branch]);
  assert.equal(history.cursor, 49);
});

test('reading updates a departure only when a jump succeeds', () => {
  const history = makeNovelJumpHistory();
  const edgeAtHit = point(2, 6, 55);
  history.commit(a, b, edgeAtHit);
  assert.deepEqual(history.departure({...edgeAtHit}), b);
  const afterReading = point(2, 7, 350);
  assert.deepEqual(history.departure(afterReading), afterReading);
  assert.deepEqual(history.entries, [a, b]);
  history.commit(afterReading, a, a, 0);
  assert.deepEqual(history.entries, [a, afterReading]);
  // A tap on the same point leaves the forward branch available.
  history.commit(a, {...a, index:8}, a);
  assert.deepEqual(history.entries, [a, afterReading]);
  history.commit(a, c, c);
  assert.deepEqual(history.entries, [a, c]);
  assert.equal(history.cursor, 1);
});

test('equal numbered paragraphs in different editions and image fractions stay distinct', () => {
  const history = makeNovelJumpHistory();
  const image = {...a, offset:undefined, fraction:.35};
  const lower = {...image, fraction:.8};
  history.commit(image, lower, lower);
  const replaced = {...lower, revision:'new-edition'};
  assert.deepEqual(history.departure(replaced), replaced);
  history.commit(lower, replaced, replaced);
  assert.deepEqual(history.entries, [image, lower, replaced]);
});

// Drive the reader's real async verification and commit path with deferred
// chapter responses. The DOM/layout boundary supplies deterministic positions.
const reader = fs.readFileSync(path.join(__dirname, '../../templates/reader.html'), 'utf8');
const source = reader.slice(reader.indexOf('function chapterPosition('), reader.indexOf('const jumps = bindNovelJumpHistory'));
function harness() {
  const history = makeNovelJumpHistory();
  let edge = a;
  const pending = [];
  const rendered = [];
  let placements = 0, saves = 0;
  const context = vm.createContext({
    KEY:'survey', _gotoSeq:0, displayedChapter:a, currentIdx:1, document:{addEventListener() {}},
    _restorePct:0, _progressReady:false, window:{_chCache:{invalidate() {}}},
    readerLayout:{
      place(target) { edge = target; placements++; },
      measuredAnchor(target) { return target; },
      characterNumber(target) { return target.offset + 1; }
    },
    readingGuide:{follow() {}},
    recapReader:{duringJump:(_current, action) => action()},
    renderChapter(ch) { context.displayedChapter = ch; rendered.push(ch.index); },
    savePos() { saves++; },
    localCatalog:false, refreshCatalogForChapter: async () => false,
    readableLines: ch => ch.content.split('\n'), $:() => ({}),
    jumps:{
      departure:() => history.departure(edge),
      commit(origin, destination, selection) { history.commit(origin, destination, edge, selection); }
    },
    fetch(url, options) {
      return new Promise(resolve => pending.push({url, options, respond(data) {
        resolve({ok:true, json:async () => data});
      }}));
    }
  });
  vm.runInContext(source, context);
  function chapter(target, overrides) {
    return {...target, name:target.title, downloaded:true,
      content:Array(12).fill('测站读数'.repeat(150)).join('\n'), ...overrides};
  }
  function jump(target, options = {}) {
    return context.readJump(target, options.active || (() => true), () => {}, {selection:options.selection});
  }
  return {history, context, jump, pending, chapter, rendered,
    scroll(point) { edge = point; }, get placements() { return placements; }, get saves() { return saves; }};
}

test('a superseded or cancelled response cannot render, save, or add a stop', async () => {
  const h = harness();
  const slow = h.jump(b);
  const fast = h.jump(c);
  const actualDeparture = {...a, offset:180};
  h.scroll(actualDeparture);
  h.pending[1].respond(h.chapter(c));
  await fast;
  h.pending[0].respond(h.chapter(b));
  await slow;
  let open = true;
  const cancelled = h.jump(b, {active:() => open});
  open = false;
  h.pending[2].respond(h.chapter(b));
  await cancelled;
  const interrupted = h.jump(b);
  ++h.context._gotoSeq; // Ordinary page turn wins.
  h.pending[3].respond(h.chapter(b));
  await interrupted;
  assert.deepEqual(h.rendered, [3]);
  assert.equal(h.saves, 1);
  assert.equal(h.placements, 1);
  assert.equal(h.history.entries.length, 2);
  assert.deepEqual(h.history.entries[0], actualDeparture);
  assert.equal(h.history.entries[1].url, c.url);
});

test('replay verifies URL, revision and character before moving the cursor', async () => {
  const h = harness();
  const first = h.jump(b);
  h.pending[0].respond(h.chapter(b));
  await first;
  for (const changes of [{url:c.url}, {revision:'changed'}, {content:'短'}, {content:'北站\n南站\n测绘'}, {downloaded:false}]) {
    const replay = h.jump(a, {selection:0});
    h.pending.at(-1).respond(h.chapter(a, changes));
    await assert.rejects(replay, /目标位置已变更/);
    assert.equal(h.history.cursor, 1);
    assert.equal(h.history.entries.length, 2);
    assert.equal(h.saves, 1);
  }
  const moved = h.jump(a, {selection:0});
  const request = h.pending.at(-1);
  assert.equal(request.url, '/api/books/survey/chapter/1?chapter_url=local%3Asurvey%2F1');
  assert.equal(request.options.cache, 'no-store');
  request.respond(h.chapter(a, {index:8}));
  await moved;
  assert.deepEqual(h.rendered, [2, 8]);
  assert.equal(h.history.cursor, 0);
  assert.equal(h.history.entries[0].index, 8);
  assert.equal(h.history.entries[0].offset, a.offset);
  assert.equal(h.history.entries.length, 2);
});
