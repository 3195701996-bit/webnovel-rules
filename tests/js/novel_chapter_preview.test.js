'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('templates/reader.html', 'utf8');
const start = html.indexOf('let previewRequest =');
const end = html.indexOf("$('#btn-prev').onclick", start);
assert.ok(start > 0 && end > start);
const nodes = new Map();
function $(id) {
  if (!nodes.has(id)) nodes.set(id, {});
  return nodes.get(id);
}
const dialog = $('#chapter-preview');
dialog.showModal = () => { dialog.open = true; };
dialog.close = () => { dialog.open = false; };
const pending = new Map();
const committed = [];
const context = vm.createContext({
  $, projectText:text => ({text}), BOOK: {chapters: ['A', 'B', 'C'].map(name => ({name}))},
  window: {_chCache: {get: idx => new Promise(resolve => pending.set(idx, resolve))}},
  chooseChapter: (idx, url) => committed.push([idx, url]),
});
vm.runInContext(html.slice(start, end), context);

async function main() {
  const late = context.previewChapter(1);
  $('#preview-close').onclick();
  const next = context.previewChapter(2);
  pending.get(2)({downloaded:true, content:'chapter two', url:'stable-b'});
  await next;
  pending.get(1)({downloaded:true, content:'stale chapter'});
  await late;
  assert.equal($('#preview-body').textContent, 'chapter two');
  assert.deepEqual(committed, []);
  $('#preview-read').onclick();
  assert.deepEqual(committed, [[2, 'stable-b']]);
  const unavailable = context.previewChapter(3);
  pending.get(3)({downloaded:false, reason:'missing'});
  await unavailable;
  assert.equal($('#preview-read').disabled, true);
  assert.equal($('#preview-read').onclick, null);
  $('#preview-close').onclick();
  assert.deepEqual(committed, [[2, 'stable-b']]);
}
main().catch(e => { console.error(e); process.exitCode = 1; });
