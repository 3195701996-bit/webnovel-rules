'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('templates/manga_reader.html', 'utf8');
const extract = name => html.match(new RegExp('function ' + name + '\\([^)]*\\) \\{[\\s\\S]*?\\n\\}'))?.[0];
const helper = extract('readerControlOwnsKey');
const handler = extract('handleReaderNavigationKey');
assert.ok(helper && handler);
const moves = [];
const ctx = vm.createContext({Boolean, settings: {mode:'scroll'}, loading:false, _curChId:'local', _locateY:-1,
  chIdx:1, chapters:[{id:'first'},{id:'middle'},{id:'last'}], chapterChosen:false, _fallbackChIdx:1,
  chIdx0:0, _entryChapterId:'', _urlChExplicit:false, _resume:null,
  window: {innerHeight:844, scrollBy: value => moves.push(['scroll',value.top]),
    scrollTo: (...args) => moves.push(['top',...args])},
  document: {querySelector:selector=>selector === '.page-view' ? {classList:{contains:()=>true}} : null, body:{scrollHeight:2000}},
  jumpChapter: i => moves.push(['chapter',i]), flipPage: delta => moves.push(['flip',delta]),
});
vm.runInContext(fs.readFileSync('static/js/manga_reader_turn_settings.js','utf8'),ctx);
vm.runInContext(`settings.turn = mangaTurnPreferences(); ${helper}; ${extract('readerNavigationCovered')};
  ${extract('resolveEntryChapter')}; ${handler};`,ctx);
function key(name, overrides={}) {
  let prevented=0;
  const e={key:name,target:{closest:()=>null},preventDefault:()=>prevented++, ...overrides};
  ctx.handleReaderNavigationKey(e);
  return prevented;
}
for (const name of ['ArrowRight','ArrowLeft','PageDown','PageUp','Home','End']) {
  assert.equal(key(name,{target:{closest:()=>({})}}),0,'native controls retain their own navigation');
  assert.equal(key(name,{target:{isContentEditable:true}}),0,'editable content retains navigation');
}
assert.deepEqual(moves,[],'range Home/End must not switch chapters or scroll the canvas');
for (const flag of ['ctrlKey','metaKey','altKey','shiftKey','isComposing','defaultPrevented']) {
  assert.equal(key('PageDown',{[flag]:true}),0);
}
assert.deepEqual(moves,[]);
assert.equal(key('PageDown'),1);
assert.deepEqual(moves.pop(),['scroll',844*.8]);
assert.equal(key('Home'),1);
assert.deepEqual(moves.pop(),['chapter',0]);
assert.equal(key('End'),1);
assert.deepEqual(moves.pop(),['chapter',2]);
ctx.settings.mode='double';
assert.equal(key('ArrowRight'),1);
assert.deepEqual(moves.pop(),['flip',2]);
Object.assign(ctx,{_fallbackChIdx:null, _curChId:'', chIdx:0, _entryChapterId:'middle', _urlChExplicit:true});
key('End');
assert.deepEqual(moves.pop(),['chapter',2],'pending history uses the stable entry ID');
ctx._entryChapterId = 'removed';
key('End');
assert.deepEqual(moves,[],'a missing deep link must not silently select a different chapter');
Object.assign(ctx,{chapterChosen:true, loading:true, chIdx:1});
key('PageDown');
assert.deepEqual(moves,[],'a pending manifest has no page to flip');
key('End');
assert.deepEqual(moves.pop(),['chapter',2],'a pending manifest can be superseded');
console.log('reader keyboard scope: range/editor/modifier keys stay local; canvas keys navigate without native double-scroll');
