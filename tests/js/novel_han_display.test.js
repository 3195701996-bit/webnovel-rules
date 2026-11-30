const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');

function reader(fetch) {
  const window = {};
  vm.runInNewContext(fs.readFileSync('static/js/novel_han_display.js', 'utf8'),
    {window, fetch, setTimeout, performance});
  return window.NovelHanDisplay;
}
const sample = '后\t後\n皇后\t皇后\n发\t發 髮\n头发\t頭髮\n㓆\t𠗣\n多\t多個\n';

test('phrase precedence, scalar offsets and simultaneous first use', async () => {
  const requests = [];
  const han = reader(async url => {
    requests.push(url);
    return {ok:true, text:async () => sample};
  });
  assert.equal((await han.load('original'))('头发'), '头发');
  assert.deepEqual(requests, []);
  const [first, second] = await Promise.all([han.load('s2t'), han.load('s2t')]);
  assert.equal(first, second);
  assert.deepEqual(requests, ['/api/reader/han/s2t.tsv']);
  const raw = 'i→头发／皇后 后发\n㓆🧭多';
  assert.equal(first(raw), 'i→頭髮／皇后 後發\n𠗣🧭多');
  assert.equal(Array.from(first(raw)).length, Array.from(raw).length);
  await assert.rejects(han.load('../other'));
  assert.equal(requests.length, 1);
});

test('one failed download or malformed response can be retried', async () => {
  const replies = [{ok:false}, {ok:true, text:async () => '<html>失效</html>'},
                   {ok:true, text:async () => ''}, {ok:true, text:async () => sample}];
  const han = reader(async () => replies.shift());
  for (let i = 0; i < 3; i++) await assert.rejects(han.load('s2t'));
  assert.equal((await han.load('s2t'))('头发'), '頭髮');
  assert.equal(replies.length, 0);
});
