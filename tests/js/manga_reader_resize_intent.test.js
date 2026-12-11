'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('templates/manga_reader.html', 'utf8');
const block = html.slice(html.indexOf('let _readerResizeTimer = null;'), html.indexOf('\nlet chapters = []'));
assert.ok(block.startsWith('let _readerResizeTimer'));
function reader() {
  const handlers = {}, timers = new Map(), seeks = [];
  let id = 0;
  const context = vm.createContext({
    window:{_curImgs:[{}, {}], addEventListener(name, fn) { handlers[name] = fn; }},
    document:{getElementById:() => ({value:'1'})},
    settings:{mode:'scroll'}, loading:false, _curGen:1, _seekGeneration:0,
    readerNavigationCovered:() => false,
    seekReaderProgress:page => seeks.push(page),
    setTimeout(fn) { timers.set(++id, fn); return id; },
    clearTimeout(key) { timers.delete(key); }, Math,
  });
  vm.runInContext(block, context);
  return {handlers, seeks, context, settle() { for (const fn of timers.values()) fn(); timers.clear(); }};
}
for (const action of ['wheel','touchmove','keyboard',null]) {
  const r = reader();
  r.handlers.resize();
  if (action === 'keyboard') r.handlers.keydown({key:'PageDown', target:{closest:() => null}});
  else if (action) r.handlers[action]();
  r.settle();
  assert.deepEqual(r.seeks, action ? [] : [1], 'new reading input must supersede pending resize restoration');
}
for (const field of ['_curGen','_seekGeneration']) {
  const r = reader(); r.handlers.resize(); r.context[field]++; r.settle();
  assert.deepEqual(r.seeks, [], 'obsolete chapter or seek must not be restored');
}
console.log('Manga resize: genuine wheel/touch/keyboard input supersedes old restoration.');
