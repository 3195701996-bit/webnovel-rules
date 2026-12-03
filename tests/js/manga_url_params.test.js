'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '../..');
const libraryId = '0123456789abcdef0123456789abcdef';
const cases = [
  {
    file: 'manga_download.html',
    end: 'const MODE =',
    query: '?source=src&cid=id%252Fsegment&title=100%25%E6%BC%AB%E7%94%BB&cover=https%3A%2F%2Fx.invalid%2Fc.jpg&ch=part%252F2&chid=chapter%252F3',
    expected: {SOURCE: 'src', CID: 'id%2Fsegment', TITLE: '100%漫画', COVER: 'https://x.invalid/c.jpg', CH_NAME: 'part%2F2', CH_ID: 'chapter%2F3'},
    vars: 'SOURCE,CID,TITLE,COVER,CH_NAME,CH_ID',
  },
  {
    file: 'manga_reader.html',
    end: '// URL 显式指定章节',
    query: `?source=komga&cid=${libraryId}~id%252Fsegment&title=100%25%E6%BC%AB%E7%94%BB`,
    expected: {SOURCE: 'komga', CID: `${libraryId}~id%2Fsegment`, TITLE: '100%漫画', IMAGE_RETRY_MS: 5000},
    vars: 'SOURCE,CID,TITLE,IMAGE_RETRY_MS',
  },
  {
    file: 'manga_detail.html',
    end: 'const chapters =',
    query: '?source=src&id=id%252Fsegment',
    expected: {SOURCE: 'src', CID: 'id%2Fsegment'},
    vars: 'SOURCE,CID',
  },
  {
    file: 'novel_detail.html',
    end: 'function fmtWords(',
    query: '?name=100%25%E5%AD%97%E7%9A%84%E4%B9%A6%25%E5%90%8D',
    expected: {NAME: '100%字的书%名'},
    vars: 'NAME',
  },
];

for (const test of cases) {
  const html = fs.readFileSync(path.join(root, 'templates', test.file), 'utf8');
  const start = html.indexOf('const params = new URLSearchParams(location.search);');
  const end = html.indexOf(test.end, start);
  assert.ok(start >= 0 && end > start, `${test.file}: parameter initialization block must exist`);
  const block = html.slice(start, end);
  assert.doesNotMatch(block, /decodeURIComponent\s*\(\s*params\.get/,
    `${test.file}: URLSearchParams values must not be decoded a second time`);
  function run(query, globals = {}) {
    const context = vm.createContext({URLSearchParams, location: {search: query}, ...globals});
    vm.runInContext(`${block}\nglobalThis.result = {${test.vars}};`, context, {filename: test.file});
    assert.deepEqual(JSON.parse(JSON.stringify(context.result)), test.expected,
      `${test.file}: percent signs and escaped separators survive one URL decoding pass`);
  }
  if (test.file !== 'manga_reader.html') {
    run(test.query);
    continue;
  }
  // The reader gets its image cooldown from the rendered stage. Exercise both
  // entry modes on a Komga book, where reconnecting normally syncs progress.
  for (const privateReading of [false, true]) {
    const requests = [];
    const window = new EventTarget();
    run(test.query + (privateReading ? '&private=1' : ''), {
      window, readerPrivate: privateReading,
      document: {getElementById: id => id === 'stage' ? {dataset: {imageRetrySeconds: '5'}} : null},
      async fetch(url, options) { requests.push([url, options.method]); },
    });
    window.dispatchEvent(new Event('online'));
    assert.deepEqual(requests, privateReading ? [] : [[`/api/home-libraries/${libraryId}/sync-progress`, 'POST']]);
  }
}

console.log('manga_url_params.test.js: percent-containing IDs and titles round-trip across all detail/read/download routes');
