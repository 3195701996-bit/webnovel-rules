'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname, '../../static/js/manga_reading_priority.js'), 'utf8');
const online = [{local: false}];
const mixed = [{local: true}, {local: false, lazy: true}];
const tick = () => new Promise(resolve => setImmediate(resolve));

function reader() {
  const requests = [], timers = new Set();
  const context = {
    AbortController, crypto: require("node:crypto").webcrypto,
    setTimeout(fn) { timers.add(fn); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    fetch(url, options) {
      assert.equal(url, '/hint');
      assert.equal(options.method, 'POST');
      assert.equal(options.headers['Content-Type'], 'application/json');
      return new Promise((resolve, reject) => {
        options.signal.addEventListener('abort', () => reject(Error('timeout')));
        const {reader_position: position, ...body} = JSON.parse(options.body);
        requests.push({body, position, resolve, reject});
      });
    }
  };
  const priority = vm.runInNewContext(script + "\ncreateMangaReadingPriority('/hint')", context);
  return {priority, requests, timers};
}

test('serializes hints and replaces intermediate chapters with the latest visible chapter', async () => {
  const {priority, requests} = reader();
  priority.select('0 %?#', false);
  priority.pageShown(mixed, 'a');
  priority.pageShown(mixed, 'a');
  priority.select('a', false);
  priority.pageShown(online, 'b');
  priority.select('b', false);
  priority.pageShown(online);
  assert.deepEqual(requests.map(r => r.body), [{chapter_id: '0 %?#', next_id: 'a'}]);
  requests[0].resolve({status: 503});
  await tick();
  assert.deepEqual(requests.map(r => r.body), [{chapter_id: '0 %?#', next_id: 'a'}, {chapter_id: 'b'}]);
  requests[1].reject(Error('offline'));
  await tick();
  priority.select('0 %?#', false);
  priority.pageShown(mixed, 'a');
  assert.equal(requests.length, 3);
});

test('reload, local-only and stale waiting hints stay silent, even after a timeout', async () => {
  const {priority, requests, timers} = reader();
  priority.select('reloaded', true);
  priority.pageShown(online, 'local');
  priority.select('local', false);
  priority.pageShown([{local: true}], 'current');
  assert.equal(requests.length, 0);
  priority.select('current', false);
  priority.pageShown(online, 'queued');
  priority.select('queued', false);
  priority.pageShown(online, 'unopened');
  priority.select('unopened', false);
  for (const expire of timers) expire();
  await tick();
  assert.equal(requests.length, 1);
  priority.pageShown(online);
  assert.deepEqual(requests[1].body, {chapter_id: 'unopened'});
});


test('a timed-out POST and the next confirmed chapter have distinct ordered positions', async () => {
  const {priority, requests, timers} = reader();
  priority.select('outbound', false);
  priority.pageShown(online);
  priority.select('return', false);
  priority.pageShown(online);
  [...timers][0]();
  await tick();
  assert.equal(requests.length, 2);
  const [session, first] = requests[0].position.split('/');
  assert.match(session, /^[a-f0-9]{32}$/);
  assert.equal(first, '1');
  assert.equal(requests[1].position, session + '/2');
  requests[1].resolve({status: 200});
});
