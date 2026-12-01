(() => {
  'use strict';
  const path = '/api/manga/favorites/check-schedule';
  const $ = id => document.getElementById(id);
  const form = $('plan');
  let revision = null, page = 1, dateRequest = 0;
  const localTime = value => new Date(value * 1000).toLocaleString();
  function record(state) {
    $('next').textContent = state.next_run_at ? '下次计划（本机时间） ' + localTime(state.next_run_at) : '定时检查已关闭';
    const r = state.last_run;
    const statuses = {running:'执行中', done:'完成', partial:'部分失败', interrupted:'已中止'};
    $('last').textContent = r ? r.date + ' · ' + statuses[r.status] + ' · 成功 ' + r.succeeded + '，失败 ' + r.failed
      + '，跳过 ' + r.skipped + '，待检查 ' + r.pending + (r.error ? ' · ' + r.error : '') : '尚无计划检查记录';
  }
  function folders(options, selected) {
    const byId = new Map(options.map(s => [s.id, s.name]));
    for (const id of selected) if (!byId.has(id)) byId.set(id, '已移除的分组');
    $('folders').replaceChildren();
    for (const [id, name] of byId) {
      const label = document.createElement('label'), box = document.createElement('input');
      box.type = 'checkbox'; box.value = id; box.checked = selected.includes(id);
      label.append(box, document.createTextNode(name)); $('folders').append(label);
    }
  }
  function selected() {
    return Array.from($('folders').querySelectorAll('input:checked'), item => item.value);
  }
  async function request(url, options) {
    const response = await fetch(url, {cache:'no-store', ...options});
    const data = await response.json();
    if (!response.ok) throw Object.assign(new Error(data.error || '请求失败'), {status:response.status});
    return data;
  }
  function display(state) {
    revision = state.revision;
    $('enabled').checked = state.enabled; $('time').value = state.time;
    form.elements.scope.value = state.scope; $('skip').checked = state.skip_unread;
    $('zone').textContent = '引擎时间 ' + state.timezone;
    folders(state.shelves, state.shelf_ids); $('folders').hidden = state.scope !== 'shelves';
    $('editor').disabled = false; $('retry').hidden = true; record(state);
  }
  let conflict = false;
  async function load() {
    $('retry').disabled = true;
    try {
      const state = await request(path);
      if (conflict) {
        revision = state.revision; folders(state.shelves, selected()); record(state);
        const names = state.shelf_ids.map(id => state.shelves.find(shelf => shelf.id === id)?.name || '已移除分组');
        const range = state.scope === 'all' ? '全部漫画收藏' : names.join('、');
        $('message').textContent = '已重读。当前保存的是' + (state.enabled ? '启用' : '关闭') + '、' + state.time
          + '、' + range + (state.skip_unread ? '、跳过未读。' : '、包含未读。') + '你的草稿已保留，请核对后保存。';
        $('save').disabled = false; $('retry').hidden = true; conflict = false; $('save').focus();
      } else { display(state); $('message').textContent = ''; }
    } catch (error) { $('message').textContent = error.message; $('retry').hidden = false; }
    finally { $('retry').disabled = false; }
  }
  form.onchange = () => { $('folders').hidden = form.elements.scope.value !== 'shelves'; };
  form.onsubmit = async event => {
    event.preventDefault();
    const scope = form.elements.scope.value;
    const data = {revision, enabled:$('enabled').checked, time:$('time').value, scope,
      shelf_ids:scope === 'all' ? [] : selected(), skip_unread:$('skip').checked};
    if (scope === 'shelves' && !data.shelf_ids.length) {
      $('message').textContent = '请选择至少一个收藏夹'; return;
    }
    $('editor').disabled = true;
    try {
      display(await request(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)}));
      $('message').textContent = '检查计划已保存';
    } catch (error) {
      $('message').textContent = error.message;
      if (error.status === 409) { conflict = true; $('retry').hidden = false; $('save').disabled = true; }
    } finally { $('editor').disabled = false; }
  };
  $('retry').onclick = load;
  $('refresh').onclick = async () => {
    try { record(await request(path)); } catch (error) { $('last').textContent = error.message; }
  };
  async function dates(target) {
    const id = ++dateRequest;
    try {
      const data = await request('/api/manga/favorites/check-schedule/dates?page=' + target);
      if (id !== dateRequest) return;
      page = data.page; $('dates').replaceChildren();
      for (const row of data.items) {
        const card = document.createElement('article');
        const title = document.createElement('a'); title.textContent = row.title;
        title.href = '/manga_detail?' + new URLSearchParams({source:row.source,id:row.comic_id}); card.append(title);
        for (const line of ['出版方预告 · ' + (row.publisher_next_date || '来源未提供'),
                            '历史估算 · ' + (row.estimated_next_date || '观察记录不足'),
                            '上次成功检查 · ' + (row.checked_at ? localTime(row.checked_at) : '尚无记录')]) {
          const text = document.createElement('p'); text.textContent = line; card.append(text);
        }
        $('dates').append(card);
      }
      $('prev').hidden = page <= 1; $('more').hidden = page >= data.pages;
      $('page').textContent = data.total ? '第 ' + page + ' / ' + data.pages + ' 页' : '暂无可查更的漫画收藏';
    } catch (error) { if (id === dateRequest) $('dates').textContent = error.message; }
  }
  $('history').ontoggle = () => { if ($('history').open) dates(1); };
  $('prev').onclick = () => dates(page - 1); $('more').onclick = () => dates(page + 1);
  load();
})();
