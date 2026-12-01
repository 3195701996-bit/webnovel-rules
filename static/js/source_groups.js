(() => {
  const api = '/api/source-groups';
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const id = params.get('group');
  const detail = key => '?group=' + encodeURIComponent(key);
  const identity = m => JSON.stringify([m.kind, m.key]);
  const baseLabel = m => (m.kind === 'manga' ? '漫画' : '小说') + ' · ' + m.name;
  const duplicates = new Set();
  const label = m => baseLabel(m) + (duplicates.has(baseLabel(m)) ? '（' + m.key + '）' : '');
  const states = {disabled: '已停用', unsupported: '当前无法搜索', missing: '已移除'};
  let group, controller;
  let active = 0, waiting = [];
  function runQueued() {
    while (active < 3 && waiting.length) {
      const search = waiting.shift();
      active += 1;
      search().finally(() => { active -= 1; runQueued(); });
    }
  }
  const node = (tag, text) => Object.assign(document.createElement(tag), {textContent: text});
  const link = (text, href) => Object.assign(node('a', text), {href});
  function setBack(text, href) {
    const parent = new URL(href, location.href);
    readerChildParent.set(parent.href, text, url => {
      if (url.pathname !== parent.pathname || url.searchParams.has('edit') || url.searchParams.has('new')) return '';
      return url.searchParams.get('group') === parent.searchParams.get('group') ? text : '';
    });
  }
  function editor(sources) {
    $('editor').hidden = false;
    $('title').textContent = group ? '编辑分组' : '新建分组';
    document.title = $('title').textContent + ' · 来源管理';
    $('name').value = group?.name || '';
    const selected = new Set((group?.members || []).map(identity));
    const choices = new Map([...sources, ...(group?.members || [])].map(m => [identity(m), m]));
    function count() { $('selected-count').textContent = '已选 ' + selected.size; }
    function render() {
      count();
      $('choices').replaceChildren();
      const filter = $('filter').value.trim().toLowerCase();
      for (const [key, m] of choices) {
        if (!(label(m) + ' ' + m.key).toLowerCase().includes(filter)) continue;
        const row = node('label', '');
        const input = document.createElement('input');
        input.type = 'checkbox'; input.checked = selected.has(key);
        input.onchange = () => {
          if (input.checked) selected.add(key); else selected.delete(key);
          count();
        };
        row.append(input, label(m) + (states[m.state] ? ' · ' + states[m.state] : ''));
        $('choices').append(row);
      }
      if (!$('choices').childElementCount) $('choices').append(node('p', '没有匹配的来源'));
    }
    $('filter').oninput = render; render();
    $('edit-form').onsubmit = async e => {
      e.preventDefault();
      const body = {op: 'save', name: $('name').value, members: Array.from(selected, key => choices.get(key))};
      if (group) Object.assign(body, {id, revision: group.revision});
      try {
        const result = await requestJSON(api, {method: 'POST', body, button: e.submitter});
        location.assign(detail(result.id));
      } catch (err) { $('error').textContent = err.message; }
    };
  }
  async function showMembers(q) {
    controller?.abort(); controller = new AbortController();
    const {signal} = controller;
    $('results').replaceChildren();
    const queue = [];
    $('results').classList.toggle('has-query', Boolean(q));
    for (const m of group.members) {
      const card = node('article', ''), status = node('p', states[m.state] || '');
      card.append(node('h2', label(m)), status); $('results').append(card);
      if (!q || m.state !== 'ready') continue;
      status.textContent = '正在搜索…';
      queue.push(async () => {
        const args = new URLSearchParams({kind: m.kind, source: m.key, q});
        try {
          const r = await requestJSON(api + '/' + id + '/search?' + args, {timeout: 45000});
          if (signal.aborted) return;
          status.textContent = r.warning || (r.rows.length ? '' : '没有匹配作品');
          for (const work of r.rows) card.append(link(work.title, work.href));
          if (r.rows.length) card.append(link('在此源查看全部', r.href));
        } catch (err) { if (!signal.aborted) status.textContent = err.message; }
      });
    }
    if (!group.members.length) $('results').append(node('p', '此分组还没有来源，可在编辑分组中添加。'));
    // An aborted HTTP connection does not stop the upstream search. Keep its slot
    // until the response arrives, and replace only work which has not started.
    waiting = queue;
    runQueued();
  }
  async function init() {
    const data = await requestJSON(api);
    group = data.groups.find(g => g.id === id);
    const names = new Set();
    const available = new Map([...data.sources, ...(group?.members || [])].map(m => [identity(m), m]));
    for (const m of available.values()) {
      const name = baseLabel(m);
      if (names.has(name)) duplicates.add(name);
      names.add(name);
    }
    if (id && !group) {
      setBack('返回分组', location.pathname); throw new Error('此分组已删除');
    }
    if (params.has('new') || (group && params.has('edit'))) return editor(data.sources);
    if (!group) {
      $('index').hidden = false; $('new').hidden = false;
      for (const g of data.groups) {
        const entry = link('', detail(g.id));
        entry.append(node('strong', g.name), node('span', g.members.length + ' 个来源'));
        $('groups').append(entry);
      }
      if (!data.groups.length) $('groups').append(node('p', '还没有来源分组'));
      return;
    }
    $('detail').hidden = false; $('edit').hidden = false;
    document.title = group.name + ' · 来源分组';
    $('title').textContent = group.name; $('edit').href = detail(id) + '&edit';
    $('remove').onclick = async e => {
      if (!confirm('删除「' + group.name + '」分组？来源仍可使用。')) return;
      try {
        await requestJSON(api, {method: 'POST', body: {op: 'remove', id, revision: group.revision}, button: e.currentTarget});
        location.assign(location.pathname);
      } catch (err) { $('error').textContent = err.message; }
    };
    $('keyword').value = params.get('q') || '';
    $('search-form').onsubmit = e => {
      e.preventDefault();
      const q = $('keyword').value.trim();
      history.replaceState(null, '', detail(id) + (q ? '&q=' + encodeURIComponent(q) : ''));
      showMembers(q);
    };
    await showMembers($('keyword').value.trim());
  }
  if (params.has('new') || (id && params.has('edit'))) setBack('取消', id ? detail(id) : location.pathname);
  else if (id) setBack('返回分组', location.pathname);
  init().catch(err => { $('error').textContent = err.message; });
})();
