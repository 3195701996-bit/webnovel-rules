// Membership and cursor have separate keys. An unloading reader cannot recreate a closed tab.
window.readerWorkTabs = (() => {
  const dialog = document.getElementById('work-tabs');
  const find = selector => dialog.querySelector(selector);
  const prefix = 'reader-work-tab:v1:', cursor = 'reader-work-position:v1:';
  const params = new URLSearchParams(location.search);
  let token = params.get('work_tab');
  const form = find('form');
  let work, capture, member, openedPosition, choices = [], shelfSeq = 0;
  const status = message => { find('[role=status]').textContent = message; };
  const slot = w => prefix + JSON.stringify([w.kind, w.source || '', w.key, w.local]);
  const read = key => JSON.parse(localStorage.getItem(key));
  const desc = w => (w.kind === 'novel' ? '小说' : '漫画 · ' + w.source) + ' · ' +
    (w.local ? '本地目录' : '完整目录') + ' · 版本 ' + w.key.slice(-12);

  function entry(w) {
    if (!token) return null;
    try {
      const saved = read(slot(w));
      if (saved?.id === token) return {position:read(cursor + token)};
    } catch { /* Missing or unreadable explicit tabs must never fall through to ordinary resume. */ }
    return {missing:true};
  }
  function members() {
    return Object.keys(localStorage).filter(k => k.startsWith(prefix)).map(read)
      .filter(Boolean).sort((a, b) => a.created - b.created);
  }
  function save() {
    if (!member) return;
    try {
      if (read(slot(member))?.id !== member.id) { member = null; return; }
      const value = dialog.open ? openedPosition : capture();
      if (value) localStorage.setItem(cursor + member.id, JSON.stringify(value));
    } catch { if (dialog.open) status('浏览器无法保存本次阅读位置。'); }
  }
  function pin(w) {
    let item = read(slot(w));
    if (!item) {
      const words = crypto.getRandomValues(new Uint32Array(4));
      const id = Array.from(words, n => n.toString(16).padStart(8, '0')).join('');
      item = {...w, id, created:Date.now()};
      localStorage.setItem(slot(w), JSON.stringify(item));
    }
    if (work && slot(w) === slot(work())) {
      member = item;
      const url = new URL(location.href);
      token = item.id;
      url.searchParams.set('work_tab', token);
      history.replaceState(history.state, '', url);
      save();
    }
    draw(); status('已固定《' + w.title + '》。');
  }
  function switchTo(item) {
    save();
    const q = new URLSearchParams({work_tab:item.id});
    if (item.local) q.set('catalog', 'local');
    let path;
    if (item.kind === 'novel') path = '/reader/' + encodeURIComponent(item.key);
    else {
      path = '/manga_reader'; q.set('source', item.source); q.set('cid', item.key); q.set('title', item.title);
    }
    const href = path + '?' + q;
    if (work) location.replace(href); else location.assign(href);
  }
  function closeTab(item) {
    const current = member?.id === item.id;
    if (read(slot(item))?.id === item.id) localStorage.removeItem(slot(item));
    localStorage.removeItem(cursor + item.id);
    if (current) {
      member = null;
      const next = members()[0];
      if (next) switchTo(next);
      else location.replace('/library?tab=downloaded&work_tabs=1');
    } else { draw(); status('已关闭《' + item.title + '》的页签。'); }
  }
  function draw() {
    const list = find('ul');
    list.replaceChildren();
    const items = members();
    for (const item of items) {
      const li = document.createElement('li');
      const open = document.createElement('button');
      const close = document.createElement('button');
      open.type = close.type = 'button'; open.className = close.className = 'btn';
      const current = member?.id === item.id;
      if (current) open.setAttribute('aria-current', 'page');
      open.textContent = (current ? '当前 · ' : '') + item.title;
      const info = document.createElement('small');
      const pos = read(cursor + item.id);
      const where = pos && (pos.title + (item.kind === 'manga' ? ' · 原第 ' + pos.page + ' 页' :
        pos.paragraph < 0 ? ' · 章首' : ' · 第 ' + (pos.paragraph + 1) + ' 段'));
      info.textContent = [desc(item), where].filter(Boolean).join(' · ');
      open.append(info);
      open.onclick = () => current ? dialog.close() : switchTo(item);
      close.textContent = '关闭页签'; close.setAttribute('aria-label', '关闭《' + item.title + '》页签 · ' + desc(item));
      close.onclick = () => safe(() => closeTab(item));
      li.append(open, close); list.append(li);
    }
    if (!items.length) status('还没有固定的作品。');
    if (work) {
      find('[data-pin]').disabled = !!member || !openedPosition;
      find('[data-pin]').textContent = member ? '当前作品已固定' : '固定当前作品';
    }
  }

  async function shelf() {
    const seq = ++shelfSeq;
    const select = form.elements.work;
    select.disabled = form.querySelector('[type=submit]').disabled = true;
    const routes = ['/api/books', '/api/manga/library', '/api/manga/favorites'];
    const result = await Promise.allSettled(routes.map(url => requestJSON(url)));
    if (seq !== shelfSeq || !dialog.open) return;
    const catalog = new Map();
    const add = w => { if (w.key) catalog.set(JSON.stringify([w.kind,w.source,w.key]), w); };
    for (const b of result[0].value?.books || []) add({kind:'novel', key:b.key, title:b.name || b.key});
    for (const c of [...(result[1].value?.comics || []), ...(result[2].value?.favorites || [])]) {
      if (c.source) add({kind:'manga', source:c.source, key:c.comic_id, title:c.title || c.comic_id});
    }
    choices = [...catalog.values()];
    select.replaceChildren(new Option('请选择作品', ''));
    choices.forEach((w,i) => select.add(new Option(w.title + ' · ' + (w.source || '小说') + ' · ' + w.key.slice(-12), String(i))));
    select.disabled = !choices.length;
    choose();
    if (result.some(r => r.status === 'rejected')) status('部分书目读取失败，可刷新书目重试。');
  }
  function choose() {
    const w = choices[form.elements.work.value];
    form.querySelector('[type=submit]').disabled = !w;
    form.elements.scope.disabled = w?.source === 'local_cbz';
    if (form.elements.scope.disabled) form.elements.scope.value = 'local';
  }
  form.elements.work.onchange = choose;
  form.onsubmit = e => {
    e.preventDefault();
    const w = choices[form.elements.work.value];
    if (w) safe(() => pin({...w, local:form.elements.scope.value === 'local'}));
  };
  find('[data-reload]').onclick = shelf;
  function safe(action) {
    try { action(); } catch { status('浏览器无法读取或保存作品页签，请检查网站存储。'); }
  }
  function open() {
    openedPosition = capture?.();
    dialog.showModal();
    save();
    status('');
    safe(draw);
    if (!work) shelf();
  }
  document.querySelector('[data-work-tabs-open]').onclick = open;
  find('[data-dismiss]').onclick = () => dialog.close();
  find('[data-pin]').onclick = () => safe(() => pin(work()));
  function refresh() {
    safe(() => {
      if (member && read(slot(member))?.id !== member.id) member = null;
      if (dialog.open) draw();
    });
  }
  addEventListener('storage', event => {
    if (!event.key || event.key.startsWith(prefix) || event.key.startsWith(cursor)) refresh();
  });
  addEventListener('pageshow', event => { if (event.persisted) refresh(); });
  function bindReader(describe, position) {
    work = describe; capture = position;
    try {
      const item = read(slot(work()));
      if (!token || item?.id === token) member = item;
    } catch {}
    find('[data-reader-actions]').hidden = false;
    addEventListener('pagehide', save);
    document.addEventListener('visibilitychange', () => { if (document.hidden) save(); });
  }
  const library = document.querySelector('[data-library-tab]');
  if (library) {
    form.hidden = false;
    if (library.dataset.libraryTab !== 'downloaded') form.elements.scope.value = 'full';
    if (params.get('work_tabs') === '1') open();
  }
  return {bindReader, entry, save, query:() => token && member?.id === token ? '&work_tab=' + token : ''};
})();
