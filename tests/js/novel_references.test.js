'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {projector} = require('../../static/js/novel_name_aliases');
const {referenceCharacter, readReferenceCandidate} = require('../../static/js/novel_references');

const chosen = {index:7, url:'local:survey-east', revision:'survey-revision',
  title:'东岸测线', paragraph:0, start:2, quote:'河口', before:'🧭𠀀', after:'基准点。'};
const chapter = {index:8, url:chosen.url, revision:chosen.revision,
  content:'🧭𠀀河口基准点。', downloaded:true};
const reader = fs.readFileSync(path.resolve(__dirname, '../../templates/reader.html'), 'utf8');
const readLocation = reader.slice(reader.indexOf('async function readLocatedChapter'), reader.indexOf('async function readBookmarkChapter'));
function reply() {
  return {count:1, items:[{...chosen, index:8}], chapter:{...chapter}};
}
const active = () => true;
const neverRead = () => assert.fail('an unverified or cancelled choice reached the reader');

test('screen offsets and user-visible character numbers count astral glyphs once', () => {
  const line = chapter.content;
  assert.deepEqual([0, 1, 2, 3, 4, 5].map(i => referenceCharacter(line, i)), [1, 1, 2, 2, 3, 4]);
  assert.equal(referenceCharacter(line), 1);
});

test('a verified paragraph can move to another catalog ordinal', async () => {
  let reads = 0;
  await readReferenceCandidate(chosen, async (path, data) => {
    assert.equal(path, '/locations/resolve');
    assert.deepEqual(data, {anchor:chosen, read:true});
    return reply();
  }, active, async (ch, anchor, current) => {
    reads++;
    assert.deepEqual(ch, chapter);
    assert.strictEqual(anchor, chosen);
    assert.equal(current(), true);
  });
  assert.equal(reads, 1);
});

test('relocated occurrences, a replaced chapter, and ambiguous choices require fresh candidates', async () => {
  for (const [field, other] of Object.entries({url:'local:survey-west', revision:'revised',
    paragraph:1, start:4, quote:'岩层'})) {
    const result = reply();
    result.items[0][field] = other;
    await assert.rejects(readReferenceCandidate(chosen, async () => result, active, neverRead), /刷新候选/);
  }
  for (const change of [{chapter:{...chapter, revision:'revised'}}, {chapter:{...chapter, url:'local:north'}},
    {chapter:null}, {count:2}, {items:[]}]) {
    await assert.rejects(readReferenceCandidate(chosen, async () => ({...reply(), ...change}), active, neverRead),
      /刷新候选/);
  }
  await assert.rejects(readReferenceCandidate(chosen, async () => {
    throw Object.assign(Error('找不到原文'), {status:409});
  }, active, neverRead), /刷新候选/);
});

test('closing the dialog while the selected chapter loads suppresses the jump', async () => {
  let deliver, open = true;
  const pending = readReferenceCandidate(chosen, () => new Promise(resolve => { deliver = resolve; }),
    () => open, neverRead);
  open = false;
  deliver(reply());
  await pending;
});

test('matching metadata alone cannot commit a stale quote or an illustration marker', async () => {
  const context = vm.createContext({BOOK:{}, readableLines: ch => ch.content.split('\n'),
    refreshCatalogForChapter: () => assert.fail('invalid content reached navigation')});
  vm.runInContext(readLocation, context);
  for (const change of [{content:'🧭𠀀东岸基准点。'}, {images:{[chapter.content]:{}}},
    {downloaded:false}, {revision:'revised'}]) {
    const result = reply();
    Object.assign(result.chapter, change);
    await assert.rejects(readReferenceCandidate(chosen, async () => result, active, (ch, anchor, current, stale) =>
      context.readLocatedChapter(ch, anchor, current, {}, stale)), /刷新候选/);
  }
});

test('long paragraphs preserve the full text, exact mark and UTF-16 history position', async () => {
  const prefix = '🧭测站'.repeat(24000);
  const anchor = {...chosen, start:Array.from(prefix).length, quote:'<em>层理</em>'};
  const ch = {...chapter, content:prefix + anchor.quote + '。'};
  let children, destination, saves = 0;
  const paragraph = {replaceChildren(...nodes) { children = nodes; }, focus() {}};
  const context = vm.createContext({
    BOOK:{}, projectionAt:() => projector([], text => text)(ch.content),
    readableLines: () => [ch.content], refreshCatalogForChapter: async () => false,
    jumps:{departure:() => chosen, commit(origin, point) { destination = point; }},
    readerLayout:{revealMark(mark, fromSchedule) { assert.equal(mark, children[1]); assert.equal(fromSchedule, false); }, measuredAnchor:point => point},
    readingGuide:{follow() {}}, window:{_chCache:{invalidateAll() {}}},
    $:() => ({children:[paragraph]}), document:{createElement:tag => ({tag, dataset:{}})},
    closeReaderToc() {}, renderChapter() {}, chapterPosition:point => point, savePos() { saves++; }
  });
  vm.runInContext(readLocation, context);
  await context.readLocatedChapter(ch, anchor, active, {close() {}, matches() { return false; }});
  assert.equal(children[0], prefix);
  assert.equal(children[1].tag, 'mark');
  assert.equal(children[1].textContent, anchor.quote);
  assert.equal(children[2], '。');
  assert.equal(destination.offset, prefix.length);
  assert.equal(saves, 1);
});
