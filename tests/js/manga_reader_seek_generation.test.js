'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('templates/manga_reader.html', 'utf8');
const extract = name => html.match(new RegExp('function ' + name + '\\([^)]*\\) \\{[\\s\\S]*?\\n\\}'))?.[0];
const scroll = extract('scrollToPage');
assert.ok(scroll);
function environment() {
  const window = {scrollY: 0, innerHeight: 844, _curImgs: [{}, {}, {}]};
  const tops = [50.1, 603.6666667, 1123.4];
  const wraps = tops.map((_, i) => ({isConnected: true, querySelector: () => null,
    getBoundingClientRect: () => ({top: tops[i] - window.scrollY})}));
  const callbacks = [], timers = [], positions = [];
  const ctx = vm.createContext({window, Math, _curGen: 1, _curChId: 'chapter',
    _locateY: -1, _userMoved: false, _seekGeneration: 0, _pendingScrollSeek: null,
    document: {documentElement:{scrollHeight:12000}, getElementById: () => null, querySelectorAll: () => wraps},
    scrollReaderTo(y) { positions.push(y); window.scrollY = Math.round(y); },
    readerPageWindow: {refresh() {
      const first = tops.findIndex((_, i) => (tops[i + 1] ?? Infinity) > window.scrollY);
      const end = tops.findIndex(y => y >= window.scrollY + window.innerHeight);
      return [first, end < 0 ? tops.length : end];
    }},
    _mountImg(...args) { callbacks.push(args[5]); },
    setTimeout(fn) { timers.push(fn); },
  });
  vm.runInContext(`${extract('currentPage')}; ${extract('readerPageDocumentTop')}; ${extract('readerScrollOffsetForPage')}; ${scroll}`, ctx);
  return {ctx, callbacks, timers, positions, tops};
}
{
  const {ctx, callbacks, timers, positions} = environment();
  ctx.scrollToPage(3);
  const firstCallbacks = callbacks.splice(0);
  ctx.scrollToPage(1);
  const homeCallbacks = callbacks.splice(0);
  ctx.scrollToPage(2);
  const before = positions.length;
  [...firstCallbacks, ...homeCallbacks].forEach(fn => fn());
  assert.equal(positions.length, before, 'late loads from older same-chapter seeks must not steal position');
  timers.slice(0,2).forEach(fn => fn());
  assert.equal(positions.length, before, 'old 3.5s correction timers must be inert');
  callbacks.forEach(fn => fn());
  timers[2]();
  assert.equal(positions.at(-1), 603.6666667 - 844 * .35);
}
for (const cancel of ['user-scroll', 'chapter-change']) {
  const {ctx, callbacks, timers, positions} = environment();
  ctx.scrollToPage(2);
  const before = positions.length;
  if (cancel === 'user-scroll') ctx._userMoved = true;
  else ctx._curGen++;
  callbacks.forEach(fn => fn());
  timers.forEach(fn => fn());
  assert.equal(positions.length, before, `${cancel} must prevent all late position corrections`);
}
// Restoring P3 while the newly filled P2 grows from a placeholder into a tall image.
for (const userScroll of [false, true]) {
  const {ctx, callbacks, tops} = environment();
  const writes = [];
  Object.assign(ctx, {
    chapters:[{id:'chapter',name:'第一话'}], chIdx:0, _histReady:true, _resumeInexact:false,
    SOURCE:'jm', CID:'comic', TITLE:'样本', settings:{mode:'scroll'},
    _postHistory:payload => writes.push(payload.pos),
    navigator:{sendBeacon:(_url, body) => { writes.push(JSON.parse(body.parts[0]).pos); return true; }},
    Blob:class { constructor(parts) { this.parts = parts; } },
  });
  vm.runInContext(extract('saveProgress') + ';' + extract('saveProgressBeacon'), ctx);
  ctx.scrollToPage(3);
  tops[2] += 1800;
  if (userScroll) ctx._userMoved = true;
  ctx.saveProgress();
  ctx.saveProgressBeacon();
  assert.deepEqual(writes, Array(2).fill(userScroll ? '第一话 P2' : '第一话 P3'));
  callbacks.shift()();  // P2 settles while P3 is still loading.
  const expected = userScroll ? 2 : 3;
  const anchor = ctx.window.scrollY + ctx.window.innerHeight * .35;
  assert.equal(anchor + .5 >= tops[2], !userScroll, 'only an active seek should realign the viewport');
  callbacks.shift()();
  assert.equal(ctx._pendingScrollSeek, null);
  assert.equal(ctx.currentPage(), expected, 'actual viewport must agree after the seek completes');
}
{
  const {ctx, callbacks} = environment();
  let finished = 0;
  ctx._mountImg = (_wrap, _img, i, _imgs, _force, settled) => {
    if (i === 1) settled(); // Earlier image is already cached.
    else callbacks.push(settled);
  };
  ctx.scrollToPage(3, () => finished++);
  assert.equal(finished, 0, 'a synchronous image callback must not finish the entire seek');
  callbacks[0]();
  assert.equal(finished, 1);
}
console.log('manga reader seek generation: rapid last/home/page2 and obsolete layout/timer callbacks passed');
