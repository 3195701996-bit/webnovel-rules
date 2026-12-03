const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const state = require('../../static/js/koreader_state.js');
const original = fs.readFileSync(path.join(__dirname, '../fixtures/koreader088/B/Atlas.sdr/metadata.pdf.lua'), 'utf8');
const sha = '2331b73215ffca59ff56f110a99e4429112f7694ccf4730714b69acfa563fbfa';
const edition = {pages:6, partial_md5:'955d7c61dbca1157956d47cd6167673a'};
const receipt = '00000000-0000-4000-8000-000000000001';
const inspect = (text, dir = 'B', hash = sha) => state.inspect(text, dir + '/Atlas.pdf', hash, edition);

test('continuous scroll imports top physical page even when the footer reached 100%', () => {
  assert.equal(inspect(original).page, 3);
  assert.equal(inspect(original).fields.get('percent_finished').raw, '1');
  assert.throws(() => inspect(original, 'A'), /目录不符/);
});

test('export preserves unrelated nested data and replaces only top-level position and pairing fields', () => {
  const notes = '["annotations"] = { [1] = { ["text"] = "引文\\n😀", ["last_page"] = 51, }, }';
  const annotated = original.replace('["annotations"] = {}', notes);
  const output = state.exported(annotated, inspect(annotated), 2, sha, receipt);
  const readBack = inspect(output);
  assert.equal(readBack.page, 2);
  assert.equal(readBack.receipt, receipt);
  assert.equal(Number(readBack.fields.get('percent_finished').raw), 2 / 6);
  assert.ok(output.includes(notes));
  const undo = output.replace(/^\s*\["webnovel_(?:pdf_sha256|exchange_id)"\].*?\n/gm, '')
    .replace('["last_page"] = 2', '["last_page"] = 3')
    .replace('["percent_finished"] = ' + (2/6), '["percent_finished"] = 1');
  assert.equal(undo, annotated);
  const same = state.exported(output, readBack, 2, sha, receipt);
  assert.equal(same, output);
  assert.throws(() => inspect(output, 'B', 'f'.repeat(64)), /版本或目录不符/);
});

test('unsupported Lua, ambiguous fields and out-of-range pages fail closed', () => {
  for (const text of [
    original.replace('["last_page"] = 3', '["last_page"] = 2, ["last_page"] = 3'),
    original.replace('["last_page"] = 3', '["last_page"] = 1 + 2'),
    original.replace('["last_page"] = 3', '["last_page"] = 7'),
    original.replace('["last_page"] = 3', '["last_page"] = 3.5'),
    original.replace('["doc_pages"] = 6', '["doc_pages"] = 5'),
    original.replace('["percent_finished"] = 1', '["percent_finished"] = true'),
    original + 'return {}',
  ]) assert.throws(() => inspect(text));
});

test('late receipt, superseded snapshot and divergence require an explicit decision; backreading alone is valid', () => {
  const last = {page:4, receipt, superseded:['old']};
  assert.match(state.conflict(last, {page:6, receipt:''}, 'x', 2), /晚到/);
  assert.match(state.conflict(last, {page:6, receipt}, 'old', 2), /晚到/);
  assert.match(state.conflict(last, {page:5, receipt}, 'x', 2), /两端/);
  assert.equal(state.conflict(last, {page:4, receipt}, 'x', 2), '');
  assert.equal(state.conflict(last, {page:2, receipt}, 'x', 4), '');
});

test('real KOReader re-save retains the edition and receipt after a cold reopen and turn', () => {
  const a = '503ecf74e3f00bb08f70a5750ab98dfa48a35425ee8f536c245ed3fa1528e885';
  const read = filename => state.inspect(fs.readFileSync(path.join(__dirname,
    '../fixtures/koreader088', filename), 'utf8'), 'A/Atlas.pdf', a,
    {pages:6, partial_md5:'9523bfba36d396c39da5f3b4c6f339ff'});
  const outgoing = read('A-exported.lua'), incoming = read('A-reopened.lua');
  assert.equal(outgoing.page, 1);
  assert.equal(incoming.page, 3);
  assert.match(incoming.receipt, /^[a-f0-9-]{36}$/);
  assert.equal(incoming.receipt, outgoing.receipt);
  assert.match(state.conflict({page:1, receipt:outgoing.receipt, superseded:[]}, incoming, 'new', 2), /两端/);
});
