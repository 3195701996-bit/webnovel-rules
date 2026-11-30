'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const scripts = path.join(__dirname, '../../static/js');
const endpoint = '/api/manga/favorites/survey/%E6%B0%B4%E5%87%86%252F01/auto-download';
const off = {available:true, enabled:false, baseline_pending:false, pending_count:0, last_error:''};
const on = {...off, enabled:true, baseline_pending:true};

function setup() {
  const requests = [];
  const context = vm.createContext({
    window:{}, AbortController, setTimeout, clearTimeout,
    fetch(url, init) {
      return new Promise(resolve => requests.push({
        url, init,
        respond(state, status = 200) {
          resolve({ok:status < 400, status, text:async () => JSON.stringify(state)});
        },
      }));
    },
  });
  vm.runInContext(fs.readFileSync(path.join(scripts, 'common.js'), 'utf8'), context);
  context.requestJSON = context.window.requestJSON;
  vm.runInContext(fs.readFileSync(path.join(scripts, 'manga_favorite_auto_download.js'), 'utf8'), context);
  const toggle = {
    setAttribute(key, value) { this[key] = value; },
    getAttribute(key) { return this[key]; },
  };
  const status = {}, retry = {}, favorite = {disabled:false};
  const help = {}, rules = {}, actions = {querySelector:() => rules};
  const controls = {'[role=switch]':toggle, '[role=status]':status, '[data-retry]':retry,
    '#auto-download-help':help, '.auto-download-actions':actions};
  const panel = {hidden:true, querySelector:key => controls[key]};
  const sync = context.mountMangaFavoriteAutoDownload(panel, favorite, 'survey', '水准%2F01');
  return {sync, panel, favorite, toggle, help, actions, rules, status, retry, requests};
}

test('explicit favorite reads server state and serializes enable and disable writes', async () => {
  const {sync, panel, favorite, toggle, help, actions, rules, status, retry, requests} = setup();
  sync(false);
  toggle.onclick();
  assert.equal(requests.length, 0);
  const read = sync(true);
  assert.equal(requests[0].url, endpoint);
  assert.equal(requests[0].init.method, 'GET');
  assert.equal(panel.hidden, true);
  requests[0].respond(off);
  await read;
  assert.equal(panel.hidden, false);
  assert.equal(toggle['aria-checked'], 'false');
  assert.equal(toggle['aria-describedby'], 'auto-download-help');
  assert.equal(help.hidden, false);
  assert.equal(actions.hidden, true);
  assert.equal(status.textContent, '');
  for (const enabled of [true, false]) {
    const write = toggle.onclick();
    toggle.onclick();
    retry.onclick();
    const n = enabled ? 1 : 2;
    assert.equal(requests.length, n + 1);
    const {url, init} = requests[n];
    assert.equal(url, endpoint);
    assert.deepEqual([init.method, init.headers['Content-Type'], JSON.parse(init.body)],
      ['POST', 'application/json', {enabled}]);
    assert.equal(toggle.disabled, true);
    assert.equal(favorite.disabled, true);
    assert.equal(toggle['aria-checked'], String(!enabled));
    requests[n].respond(enabled ? on : off);
    await write;
    assert.equal(toggle['aria-checked'], String(enabled));
    assert.equal(toggle.disabled, false);
    assert.equal(favorite.disabled, false);
    assert.equal(help.hidden, true);
    assert.equal(actions.hidden, false);
    assert.equal(rules.hidden, !enabled);
    assert.equal(toggle['aria-describedby'], 'auto-download-status');
    if (enabled) assert.match(status.textContent, /下次成功检查建立基线/);
    else assert.match(status.textContent, /已停止自动下载新章.*已有任务/);
  }
});

test('a failed write can only be retried by reading current settings first', async () => {
  const {sync, toggle, help, actions, status, retry, requests} = setup();
  const read = sync(true);
  requests[0].respond(on);
  await read;
  const write = toggle.onclick();
  requests[1].respond({error:'测绘资料库繁忙'}, 503);
  await write;
  assert.equal(toggle.disabled, true);
  assert.match(status.textContent, /未能确认保存结果.*测绘资料库繁忙/);
  assert.equal(retry.hidden, false);
  assert.equal(help.hidden, true);
  assert.equal(actions.hidden, true);
  const check = retry.onclick();
  retry.onclick();
  toggle.onclick();
  assert.equal(requests.length, 3);
  assert.equal(requests[2].init.method, 'GET');
  requests[2].respond({...on, baseline_pending:false, pending_count:2, last_error:'测深线暂缓入队'});
  await check;
  assert.equal(toggle['aria-checked'], 'true');
  assert.match(status.textContent, /基线已建立.*待入队 2 章.*测深线暂缓入队.*下一轮检查时重试/);
});

test('failed and malformed reads offer a retry, unavailable and legacy routes hide the control', async () => {
  const {sync, panel, toggle, retry, requests} = setup();
  for (const [data, code, hidden] of [
    [{error:'图册暂不可读'}, 503, false], [{enabled:false}, 200, false],
    [{...off, available:false}, 200, true], [{error:'HTTP 404'}, 404, true],
  ]) {
    const read = sync(true);
    requests.at(-1).respond(data, code);
    await read;
    assert.equal(panel.hidden, hidden);
    assert.equal(toggle.hidden, true);
    if (!hidden) assert.equal(retry.disabled || retry.hidden, false);
  }
});

test('removing and re-adding a favorite invalidates earlier replies, including errors', async () => {
  const {sync, panel, toggle, retry, requests} = setup();
  const first = sync(true);
  sync(false);
  requests[0].respond(on);
  await first;
  assert.equal(panel.hidden, true);
  const second = sync(true);
  sync(false);
  const third = sync(true);
  requests[2].respond(off);
  await third;
  requests[1].respond({error:'旧请求失败'}, 503);
  await second;
  assert.equal(panel.hidden, false);
  assert.equal(toggle['aria-checked'], 'false');
  assert.equal(retry.hidden, true);
});

test('detail refresh uses per-book membership and falls back to a legacy favorites list', async () => {
  const template = fs.readFileSync(path.join(scripts, '../../templates/manga_detail.html'), 'utf8');
  const row = {dataset:{}, style:{}};
  const retry = {}, message = {}, errorBox = {style:{}, querySelector:() => retry};
  const paths = [], eligibility = [];
  const context = vm.createContext({
    SOURCE:'survey', CID:'水准%2F01', LOCAL_CATALOG:false, detail:{}, IDENTITY_SOURCE:s => s,
    document:{querySelector:() => row, getElementById:id => id === 'favorite-error' ? errorBox : message},
    syncAutoDownload:value => eligibility.push(value),
  });
  for (const fn of ['renderFavorite', 'loadFavState']) {
    const body = template.match(new RegExp('(?:async )?function ' + fn + '\\([^)]*\\) \\{[\\s\\S]*?\\n\\}'));
    vm.runInContext(body[0], context);
  }
  async function refresh(responses) {
    paths.length = 0;
    context.fetch = async url => {
      paths.push(url);
      const [status, data] = responses.shift();
      return {ok:status === 200, status, json:async () => data};
    };
    await context.loadFavState();
    assert.equal(responses.length, 0);
  }
  await refresh([[200, {favorite:true}]]);
  assert.deepEqual(paths, [endpoint.slice(0, -'/auto-download'.length)]);
  assert.equal(eligibility.at(-1), true);
  await refresh([[404, {}], [200, {favorites:[{source:'survey', comic_id:context.CID}]}]]);
  assert.equal(paths[1], '/api/manga/favorites');
  assert.equal(row.dataset.fav, '1');
  context.detail = {local_only:true};
  await refresh([[200, {favorite:true}]]);
  assert.equal(eligibility.at(-1), false);
  context.detail = {};
  await refresh([[200, {favorite:false}]]);
  assert.equal(eligibility.at(-1), false);
  assert.equal(row.dataset.fav, '0');
  await refresh([[503, {error:'测绘图册暂不可读'}]]);
  assert.equal(eligibility.at(-1), false);
  assert.equal(row.disabled, true);
  assert.equal(retry.disabled, false);
  assert.match(message.textContent, /测绘图册暂不可读/);
});
