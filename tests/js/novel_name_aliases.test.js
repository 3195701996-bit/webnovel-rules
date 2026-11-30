'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const {defaults, validate, activeRules, projector} = require('../../static/js/novel_name_aliases');

const rule = (source, display, enabled = true) => ({source, display, enabled});
const identity = text => text;
const project = (raw, rules, convert = identity) => projector(rules, convert)(raw);

test('source and display independently reject invalid input and preserve legal surveying names verbatim', () => {
  const astral = '𠮷'.repeat(80);
  const invalid = ['', ' \u2003\u3000', '𠮷'.repeat(81), '桩\u007F号', '桩\u0085号', '桩\u2028号', '桩\u2029号',
    '桩\uD800号', '桩\uDC00号', ...Array.from({length:32}, (_, i) => '桩' + String.fromCharCode(i) + '号')];
  for (const field of ['source', 'display']) {
    for (const value of invalid) assert.throws(() => validate({enabled:true, rules:[{...rule('桩', '站'), [field]:value}]}));
  }
  const rules = [rule('  第四站  ', astral), rule(astral, '  后视员  ', false), rule('A-1', 'a'), rule('a-1', 'A')];
  const state = validate({enabled:true, rules});
  assert.deepEqual(activeRules(state), [{source:'  第四站  ', display:astral}, {source:'A-1', display:'a'}, {source:'a-1', display:'A'}]);
  assert.deepEqual(activeRules({...state, enabled:false}), []);
  assert.equal(state.rules[1].display, '  后视员  ');
  assert.deepEqual(defaults().rules, []);
});

test('capacity and uniqueness include disabled names, and distinguish exact Unicode sequences', () => {
  const rules = Array.from({length:32}, (_, i) => rule('尺号' + i, '水准尺', false));
  validate({enabled:false, rules});
  assert.throws(() => validate({enabled:false, rules:[...rules, rule('新尺', '新尺')]}), /32/);
  assert.throws(() => validate({enabled:true, rules:[rule('尺甲', '东'), rule('尺甲', '西', false)]}), /已有/);
  validate({enabled:true, rules:[rule('é', '测站甲'), rule('e\u0301', '测站乙')]});
});

test('leftmost longest literal matches consume original text once and split Han phrases at their edges', () => {
  const rules = [rule('北', '后'), rule('北站', '台后'), rule('站后坡', '站'),
    rule('台后', '测站'), rule(' A.1 ', '  $& 北  '), rule('a.1', '<后>')];
  const chunks = [];
  const convert = s => { chunks.push(s); return s.replaceAll('后坡', '後坡').replaceAll('北站后', '北站後'); };
  const raw = '测员守北站后坡，北和台后； A.1 /a.1/ AX1 。';
  const result = project(raw, rules, convert);
  assert.equal(result.text, '测员守台后後坡，后和测站；  $& 北  /<后>/ AX1 。');
  assert.deepEqual(chunks, ['测员守', '后坡，', '和', '；', '/', '/ AX1 。']);
});

test('range boundaries include a complete replacement and follow adjacent astral Han width changes', () => {
  const raw = '㓆𠮷北岸队长尺𠮷。';
  const pairs = [rule('北岸', ' 东𠮷测站 '), rule('队长', '甲')];
  const han = s => s.replaceAll('㓆', '𠗣').replaceAll('𠮷', '吉');
  const result = project(raw, pairs, han);
  assert.equal(result.text, '𠗣吉 东𠮷测站 甲尺吉。');
  const rawStart = raw.indexOf('北岸'), shownStart = result.text.indexOf(' 东');
  const rawEnd = rawStart + 2, shownEnd = shownStart + pairs[0].display.length;
  for (let at = shownStart + 1; at < shownEnd; at++) {
    assert.equal(result.sourceOffset(at), rawStart);
    assert.equal(result.sourceOffset(at, true), rawEnd);
  }
  assert.equal(result.sourceOffset(shownStart, true), rawStart);
  assert.equal(result.sourceOffset(shownEnd), rawEnd);
  assert.equal(result.displayOffset(rawStart + 1), shownStart);
  assert.equal(result.displayOffset(rawStart + 1, true), shownEnd);
  assert.equal(result.displayOffset(raw.indexOf('长')), shownEnd);
  assert.equal(result.displayOffset(raw.indexOf('长'), true), shownEnd + 1);
  for (const char of ['尺', '。']) {
    assert.equal(result.sourceOffset(result.text.indexOf(char)), raw.indexOf(char));
    assert.equal(result.displayOffset(raw.indexOf(char)), result.text.indexOf(char));
  }
  assert.equal(result.sourceOffset(result.text.length), raw.length);
  assert.equal(result.sourceOffset(1), 0);
  assert.equal(result.sourceOffset(1, true), 1);
  assert.equal(result.displayOffset(2), 2);
  assert.equal(result.displayOffset(2, true), 3);
});

test('a mark spanning parts of two names retains its exact original quote across preference changes', () => {
  const reader = fs.readFileSync('templates/reader.html', 'utf8');
  const context = vm.createContext({document:{createElement:() => ({dataset:{}})}});
  vm.runInContext(reader.slice(reader.indexOf('function markExcerpt('), reader.indexOf('async function readBookmarkChapter')), context);
  const raw = '🧭北岸测组在南岸定位。';
  const sourceStart = raw.indexOf('岸'), sourceEnd = raw.indexOf('定位') - 1;
  const para = {replaceChildren(...nodes) { this.nodes = nodes; }};
  const run = (rules, start, end) => context.markExcerpt(para, project(raw, rules), start, end);
  const mark = run([rule('北岸测组', '北'), rule('南岸', ' <南𠮷> ')], sourceStart, sourceEnd);
  assert.deepEqual(para.nodes, ['🧭', mark, '定位。']);
  assert.equal(mark.textContent, '北在 <南𠮷> ');
  const restored = run([], +mark.dataset.sourceStart, +mark.dataset.sourceEnd);
  assert.equal(restored.textContent, '岸测组在南');
  assert.deepEqual(para.nodes, ['🧭北', restored, '岸定位。']);
});

test('page and guide positions remember an interior display offset only within the current rendering', () => {
  const js = fs.readFileSync('static/js/novel_reader_layout.js', 'utf8');
  const control = {addEventListener() {}, querySelector() { return control; }};
  const context = vm.createContext({document:{querySelector:() => control}, ResizeObserver:class {}});
  vm.runInContext(js, context);
  const raw = '🧭测站长签字。', rules = [rule('测站长', '北岸测站的轮班负责人')];
  let line = project(raw, rules);
  const layout = context.bindNovelReaderLayout(() => {}, () => line);
  const index = line.text.indexOf('班');
  const anchor = layout.anchorAt(0, index, 12);
  assert.equal(layout.visualOffset(anchor), index);
  assert.equal(anchor.offset, raw.indexOf('测'));
  assert.equal(layout.characterNumber(anchor), 2);
  const saved = JSON.parse(JSON.stringify(anchor));
  assert.deepEqual(saved, {paragraph:0, offset:2, inset:12});
  assert.equal(layout.visualOffset(saved), 2);
  line = project(raw, []);
  assert.equal(layout.visualOffset(anchor), 2);
});

function searchHarness() {
  function node() {
    return {children:[], append(...children) { this.children.push(...children); },
      replaceChildren() { this.children = []; }, focus() {}};
  }
  const nodes = new Map();
  function element(key) {
    if (!nodes.has(key)) nodes.set(key, node());
    return nodes.get(key);
  }
  const dialog = element('#novel-locations');
  dialog.querySelector = element;
  const requests = [];
  const settings = {mode:'s2t', aliases:[{source:'测站长', display:' 北岸负责人 '}]};
  let respond;
  const context = vm.createContext({document:{querySelector:element, createElement:node}, URLSearchParams,
    fetch(url, options) {
      requests.push({url, method:options.method, body:options.body && JSON.parse(options.body)});
      return new Promise(resolve => {
        respond = (next, items = []) => resolve({ok:true, json:async () => ({items, searched:1, total:2, missing:0, next})});
      });
    }});
  vm.runInContext(fs.readFileSync('static/js/novel_locations.js', 'utf8'), context);
  context.bindNovelLocations({key:'北岸', getHanMode:() => settings.mode, getAliasRules:() => settings.aliases});
  const submit = () => element('form').onsubmit({preventDefault() {}});
  async function reply(next, items) {
    respond(next, items);
    await new Promise(resolve => setImmediate(resolve));
  }
  return {element, settings, requests, submit, reply};
}

test('display search pages with active pairs and resets an in-flight cursor when preferences change', async () => {
  const {element, settings, requests, submit, reply} = searchHarness();
  const path = '/api/books/' + encodeURIComponent('北岸') + '/text-search';
  const query = '岸负责';
  element('input').value = query;
  submit();
  assert.deepEqual(requests[0], {url:path, method:'POST', body:{q:query, cursor:'', han:'s2t', aliases:settings.aliases}});
  await reply('survey-page-2');
  assert.equal(requests[1].body.cursor, 'survey-page-2');
  settings.aliases = [];
  await reply('stale-page-3');
  assert.equal(requests.length, 2);
  assert.match(element('[role=status]').textContent, /重新查找/);
  submit();
  const url = new URL(requests[2].url, 'http://localhost');
  assert.equal(requests[2].method, 'GET');
  assert.equal(requests[2].body, undefined);
  assert.deepEqual(Object.fromEntries(url.searchParams), {q:query, cursor:'', han:'s2t'});
  await reply('');
  settings.mode = 'original';
  submit();
  assert.equal(new URL(requests[3].url, 'http://localhost').searchParams.has('han'), false);
  await reply('');
});

test('display search preserves edge spaces and restarts pagination when only those spaces change', async () => {
  const {element, requests, settings, submit, reply} = searchHarness();
  const input = element('input'), more = element('.locations-more');
  const hit = {title:'北岸测绘交接簿', paragraph:0, before:'由', quote:'测站长', after:'签字。'};
  input.value = ' 北岸负责人 ';
  submit();
  assert.deepEqual(requests[0].body, {q:input.value, cursor:'', han:'s2t', aliases:settings.aliases});
  await reply('second', [hit]);
  more.onclick();
  assert.deepEqual(requests[1].body, {...requests[0].body, cursor:'second'});
  await reply('third', [hit]);
  input.value = '北岸负责人 ';
  more.onclick();
  assert.deepEqual(requests[2].body, {...requests[0].body, cursor:'', q:input.value});
  await reply('');

  for (const value of ['', ' \u3000\u0085 ', ' ' + '𠮷'.repeat(119) + ' ']) {
    input.value = value;
    submit();
    assert.equal(requests.length, 3);
  }
  settings.aliases = [];
  input.value = '  测站长　';
  submit();
  assert.equal(requests[3].method, 'GET');
  assert.equal(new URL(requests[3].url, 'http://localhost').searchParams.get('q'), '测站长');
  await reply('second', [hit]);
  input.value = ' 测站长 ';
  more.onclick();
  const params = new URL(requests[4].url, 'http://localhost').searchParams;
  assert.equal(params.get('q'), '测站长');
  assert.equal(params.get('cursor'), 'second');
  await reply('');
});
