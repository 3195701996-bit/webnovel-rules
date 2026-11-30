(() => {
  'use strict';
  const status = document.getElementById('status');
  const sections = document.getElementById('sections');
  const refresh = document.getElementById('refresh');
  const api = '/api/discovery-feed';
  const cards = new Map();
  const sort = document.getElementById('sort');
  let sorting = false;
  let moving = false;
  let order = [];
  function arrange() {
    sort.hidden = order.length < 2;
    if (sort.hidden) sorting = false;
    sort.textContent = sorting ? '完成排序' : '调整顺序';
    sort.setAttribute('aria-pressed', String(sorting));
    for (const [index, id] of order.entries()) {
      const c = cards.get(id);
      if (!c) continue;
      if (sections.children[index] !== c.section) sections.insertBefore(c.section, sections.children[index] || null);
      c.up.hidden = c.down.hidden = !sorting;
      c.up.disabled = moving || index === 0;
      c.down.disabled = moving || index === order.length - 1;
      c.list.hidden = c.info.hidden = c.open.hidden = c.retry.hidden = sorting;
    }
  }
  sort.onclick = () => { sorting = !sorting; arrange(); };
  async function move(id, direction) {
    if (moving) return;
    moving = true;
    arrange();
    try {
      const data = await requestJSON(api + '/' + id + '/move', {method: 'POST', body: {direction}});
      order = data.ids;
    } catch (error) { status.textContent = error.message; }
    finally { moving = false; arrange(); }
  }
  let working = false;
  let ttl = 900;
  function element(tag, text, style) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (style) node.className = style;
    return node;
  }
  function display(card, item, error) {
    const sameRows = card.rendered && JSON.stringify(card.item.rows) === JSON.stringify(item.rows);
    card.item = item;
    card.info.textContent = [error || item.error,
      item.success ? '上次取得结果 ' + new Date(item.success * 1000).toLocaleString() : '',
      !item.rows.length && !error && !item.error && item.success ? '暂时没有匹配作品' : '',
    ].filter(Boolean).join(' · ');
    if (sameRows) return;
    card.rendered = true;
    card.list.replaceChildren(...item.rows.map(work => {
      const row = element('li');
      const link = element('a', work.title);
      link.href = work.href;
      row.append(link, document.createTextNode(' · ' + [work.author, work.source_name].filter(Boolean).join(' · ')));
      const manga = item.query.kind.startsWith('manga');
      const edition = manga ? {...work, id:work.key} :
        {...work, source_uid:work.source, book_url:work.key, name:work.title};
      if ((!edition.source_name || edition.source_name === work.source) && item.query.source === work.source) {
        edition.source_name = item.source_name;
      }
      DiscoveryQuickActions.bind(row, row, work.title, () => discoveryEditions(manga ? 'manga' : 'novel', edition));
      return row;
    }));
  }
  async function update(card, force) {
    if (card.busy || (!force && Date.now() / 1000 - card.item.checked < ttl)) return;
    card.busy = true;
    card.retry.disabled = true;
    card.retry.textContent = '刷新中…';
    try {
      const result = await requestJSON(api + '/' + card.item.id + '/refresh', {method: 'POST', body: {force}, timeout: 55000});
      display(card, result.item);
    } catch (error) { display(card, card.item, error.message); }
    finally { card.busy = false; card.retry.disabled = false; card.retry.textContent = '刷新此订阅'; }
  }
  function create(item) {
    const section = element('section', '', 'card');
    const title = element('h2', item.name);
    const info = element('p');
    info.setAttribute('role', 'status');
    const list = element('ul');
    const open = element('a', '查看全部', 'btn small');
    open.href = item.href;
    const retry = element('button', '刷新此订阅', 'btn small');
    const actions = element('div', '', 'actions');
    const up = element('button', '上移', 'btn small');
    const down = element('button', '下移', 'btn small');
    up.onclick = () => move(item.id, 'up');
    down.onclick = () => move(item.id, 'down');
    actions.append(open, retry, up, down);
    section.append(title, element('p', item.description), actions, info, list);
    sections.append(section);
    const card = {item, section, info, list, open, retry, up, down, busy: false};
    retry.onclick = () => update(card, true);
    cards.set(item.id, card);
    return card;
  }
  async function load(force = false) {
    if (working || moving || document.hidden) return;
    working = true;
    refresh.disabled = true;
    try {
      const result = await requestJSON(api);
      ttl = result.ttl_seconds;
      const ids = new Set(result.items.map(i => i.id));
      for (const [id, card] of cards) if (!ids.has(id)) { card.section.remove(); cards.delete(id); }
      const queue = result.items.map(item => {
        const card = cards.get(item.id) || create(item);
        if (!card.busy) display(card, item);
        return card;
      });
      order = result.items.map(item => item.id);
      arrange();
      status.textContent = queue.length ? '' : '还没有订阅。在搜索或分类页保存条件，再到「管理订阅」点「订阅」。';
      const worker = async () => { while (queue.length) await update(queue.shift(), force); };
      await Promise.all([worker(), worker(), worker()]);
    } catch (error) { status.textContent = error.message; }
    finally { working = false; refresh.disabled = false; }
  }
  refresh.onclick = () => load(true);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
  window.addEventListener('pageshow', () => load());
  setInterval(() => load(), 60000);
})();
