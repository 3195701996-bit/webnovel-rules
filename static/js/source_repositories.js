(() => {
  const $ = id => document.getElementById(id);
  const base = '/api/sources/repositories';
  const pageSize = 60;
  let catalog, busy = false, limit = pageSize;
  async function request(path, method = 'GET', body) {
    const r = await fetch(path, {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const data = await r.json();
    if (!r.ok) throw Error(data.error || '读取失败');
    return data;
  }
  async function run(fn, pending = '读取中…') {
    if (busy) return;
    busy = true;
    $('status').textContent = pending;
    try { $('status').textContent = await fn() || ''; }
    catch (e) { $('status').textContent = e.message; }
    finally { busy = false; }
  }
  function el(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }
  function button(text, fn) {
    const b = el('button', text);
    b.className = 'btn';
    b.onclick = fn;
    return b;
  }
  async function home() {
    const list = await request(base);
    const previousId = catalog?.id;
    catalog = null;
    $('detail').hidden = true;
    $('home').hidden = false;
    readerChildParent.set();
    let returnFocus = $('new').elements.url;
    $('saved').replaceChildren(...list.saved.map(s => {
      const choice = button(s.url + ' · ' + s.count + ' 项', () => run(async () => open(await request(base + '/' + s.id))));
      if (s.id === previousId) returnFocus = choice;
      return choice;
    }));
    if (!list.saved.length) $('saved').textContent = '还没有订阅仓库';
    $('presets').replaceChildren(...list.presets.map(s => button(s.name, () => refresh(s.url))));
    if (previousId) returnFocus.focus();
  }
  function refresh(url) {
    run(async () => open(await request(base, 'POST', {url})), '正在读取仓库清单…');
  }
  function open(data) {
    const entering = !catalog;
    if (catalog?.id !== data.id) {
      $('filter').value = '';
      $('state').value = '';
      limit = pageSize;
    }
    catalog = data;
    $('back').href = location.href;
    $('back').textContent = '← 仓库列表';
    $('home').hidden = true;
    $('detail').hidden = false;
    $('address').textContent = data.url + ' · ' + data.items.length + ' 项 · ' + data.checked.replace('T', ' ');
    draw();
    if (entering) $('back').focus();
  }
  function sampleText(s) {
    const labels = {verified:'读到样章', partial:'部分通过', failed:'取样失败', unsupported:'缺少运行环境'};
    return [labels[s.status], s.tested_at, s.stages?.search?.sample?.name,
      ...['search','toc','content'].map(k => s.stages?.[k]?.detail), s.stages?.content?.sample?.name,
      s.stages?.content?.excerpt, s.reason].filter(Boolean).join(' · ');
  }
  function draw() {
    const filter = $('filter').value.toLowerCase().trim();
    const entries = catalog.items.filter(r =>
      (!$('state').value || r.state === $('state').value) &&
      [r.name, r.url, r.language, r.format].some(v => v?.toLowerCase().includes(filter)));
    const content = document.createDocumentFragment();
    for (const row of entries.slice(0, limit)) {
      const article = el('article', '');
      const evidence = el('p', row.last_sample ? sampleText(row.last_sample) : '');
      article.append(el('h2', row.name), el('p', [row.language, row.format, row.note].join(' · ')));
      if (row.url) article.append(el('p', row.url));
      if (row.fields?.length) article.append(el('p', '变更字段 · ' + row.fields.join('、')));
      const act = (action, text) => run(async () => {
        evidence.textContent = text + '中…';
        try {
          const result = await request(base+'/'+catalog.id+'/action', 'POST',
            {generation: catalog.generation, index: row.index, expected: row.expected, action});
          if (result.impact) {
            const i = result.impact;
            evidence.textContent = [`本地 ${i.books} 部作品，已缓存 ${i.chapters} 章`, ...i.names].join(' · ');
            return '已核对书库';
          }
          if (result.sample) {
            row.last_sample = result.sample;
            evidence.textContent = sampleText(result.sample);
            return '已完成取样';
          }
          open(await request(base + '/' + catalog.id));
          return result.message;
        } catch (err) { evidence.textContent = err.message; throw err; }
      }, text + '中…');
      const ops = el('div', '');
      ops.className = 'actions';
      if (row.state !== 'unsupported') ops.append(button('试读样章', () => act('sample', '取样')));
      if (row.state === 'new') ops.append(button('安装此源', () => act('install', '安装')));
      if (row.state === 'update') ops.append(button('查看更新影响', () => act('impact', '核对书库')));
      if (row.state === 'update') ops.append(button('更新此源', () => act('install', '更新')));
      if (row.rollback) ops.append(button('撤回规则更新', () => act('rollback', '撤回')));
      evidence.setAttribute('role','status');
      article.append(ops, evidence);
      content.append(article);
    }
    $('rows').replaceChildren(content);
    $('more').hidden = entries.length <= limit;
    $('more').textContent = '再显示 ' + Math.min(pageSize, Math.max(0, entries.length - limit)) + ' 项';
    if (!entries.length) $('rows').textContent = '没有匹配的书源';
  }
  $('new').onsubmit = e => { e.preventDefault(); refresh(e.target.elements.url.value.trim()); };
  function filterChanged() { limit = pageSize; draw(); }
  $('filter').oninput = filterChanged;
  $('state').onchange = filterChanged;
  $('more').onclick = () => { limit += pageSize; draw(); };
  $('refresh').onclick = () => refresh(catalog.url);
  $('forget').onclick = () => run(async () => { await request(base+'/'+catalog.id,'DELETE'); await home(); return '已取消订阅，已安装的书源仍可使用'; });
  $('back').onclick = e => {
    if (!catalog || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    run(home);
  };
  run(home);
})();
