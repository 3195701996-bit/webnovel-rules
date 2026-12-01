(() => {
  const dialog = document.getElementById('parallel-reader'), picker = document.getElementById('compare-picker');
  const find = selector => dialog.querySelector(selector);
  const status = find('.compare-feedback'), recovery = find('.compare-recovery');
  const endpoint = '/api/books/' + encodeURIComponent(KEY) + '/parallel-reading';
  const bookPath = key => '/api/books/' + encodeURIComponent(key);
  const panes = {}, dirty = new Map(), compact = matchMedia('(max-width:719px)');
  let session, active, generation = 0, transition = false, conflict = false;
  let writes = Promise.resolve(), timer, pickerSeq = 0, candidates = [], pickerSide, limit;
  const labels = new Map(), ambiguousCodes = new Set();
  let entry, retrySave;
  for (const el of dialog.querySelectorAll('[data-pane]')) {
    const side = el.dataset.pane;
    panes[side] = {side, el, article:el.querySelector('article'), toc:el.querySelector('select'),
      notice:el.querySelector('[role=status]'), seq:0, key:null, chapter:null, anchor:null};
  }

  function report(error, retry = flush) {
    retrySave = retry;
    status.textContent = error.message;
    recovery.hidden = false;
    conflict ||= error.data?.code === 'session_changed';
    find('[data-retry]').hidden = !session || conflict;
  }
  function enqueue(fn) {
    const task = writes.then(fn);
    writes = task.catch(() => {});
    return task;
  }
  async function write(changes) {
    if (conflict) throw Error('另一窗口已更新对读，请重新读取。');
    const body = {revision:session.revision, ...changes};
    const keepalive = new Blob([JSON.stringify(body)]).size < 65536;
    const stored = await requestJSON(endpoint, {method:'POST', keepalive, body});
    session = stored;
    recovery.hidden = true;
    status.textContent = '';
  }
  function flush() {
    clearTimeout(timer);
    return enqueue(async () => {
      if (!session) return;
      const changes = Object.fromEntries(dirty);
      const patch = {};
      if (Object.keys(changes).length) patch.positions = changes;
      if (active !== session.active) patch.active = active;
      if (!Object.keys(patch).length) return;
      await write(patch);
      for (const [key, cursor] of Object.entries(changes)) {
        if (dirty.get(key) === cursor) dirty.delete(key);
      }
    });
  }
  function schedule() {
    clearTimeout(timer);
    if (!conflict) timer = setTimeout(() => flush().catch(report), 350);
  }
  function visible(p) { return dialog.open && p.article.clientHeight > 0; }
  function topEdge(p) { return p.article.getBoundingClientRect().top + p.article.clientTop; }
  function remember(p) {
    if (!p.chapter || !visible(p) || p.top === p.article.scrollTop) return;
    const nodes = p.article.children, top = topEdge(p);
    let low = 0, high = nodes.length - 1;
    while (low < high) {
      const mid = (low + high) >>> 1;
      if (nodes[mid].getBoundingClientRect().bottom <= top) low = mid + 1;
      else high = mid;
    }
    const rect = nodes[low].getBoundingClientRect();
    const fraction = Math.min(1000, Math.max(0, Math.round(1000 * (top - rect.top) / Math.max(1, rect.height))));
    p.anchor = {...p.anchor, paragraph:low - 1, fraction};
    p.top = p.article.scrollTop;
    dirty.set(p.key, p.anchor);
    schedule();
  }
  function place(p) {
    if (!visible(p) || !p.chapter || !p.anchor) return;
    if (p.pct != null) {
      p.article.scrollTop = (p.article.scrollHeight - p.article.clientHeight) * p.pct / 100;
      p.top = null;
      p.pct = null;
      remember(p);
    } else {
      const node = p.article.children[p.anchor.paragraph + 1];
      if (!node) return;
      const rect = node.getBoundingClientRect();
      p.article.scrollTop += rect.top - topEdge(p) + rect.height * p.anchor.fraction / 1000;
      p.top = p.article.scrollTop;
    }
    if (p.markOnShow) {
      dirty.set(p.key, p.anchor);
      p.markOnShow = false;
      schedule();
    }
  }
  function activeSide(side) {
    active = side;
    dialog.dataset.active = side;
    for (const tab of dialog.querySelectorAll('[data-side]')) {
      tab.setAttribute('aria-pressed', String(tab.dataset.side === side));
    }
    if (compact.matches) place(panes[side]);
  }
  function identity(book) {
    return [labels.get(book.key), book.original_format?.toUpperCase() || (book.local_import ? '本地导入' : book.source_uid),
      book.author, '#' + (ambiguousCodes.has(book.key.slice(-8)) ? book.key : book.key.slice(-8))].filter(Boolean).join(' · ');
  }
  function render(ch, key, lines) {
    const items = document.createDocumentFragment();
    const heading = document.createElement('h4'); heading.textContent = ch.name; items.append(heading);
    for (const line of lines) {
      const para = document.createElement('p'), asset = ch.images?.[line];
      if (asset && /^[0-9a-f]{64}\.(jpg|png|gif|webp)$/.test(asset.file)) {
        const image = new Image(); image.loading = 'lazy';
        image.src = bookPath(key) + '/assets/' + asset.file;
        image.alt = asset.decorative ? '' : asset.alt || '插图';
        if (asset.width > 0 && asset.height > 0) { image.width = asset.width; image.height = asset.height; }
        para.append(image);
      } else para.textContent = line;
      items.append(para);
    }
    return items;
  }
  function paneError(p, message) {
    p.chapter = p.anchor = null;
    p.toc.value = ''; p.notice.textContent = message;
    p.article.replaceChildren();
  }
  async function chapter(p, row, saved, pct, mark) {
    const token = ++p.seq, key = p.key;
    p.chapter = null;
    p.article.replaceChildren();
    p.notice.textContent = '正在读取正文…';
    try {
      const ch = await requestJSON(bookPath(key) + '/chapter/' + row.index + '?' +
        new URLSearchParams({chapter_url:row.url}), {cache:'no-cache'});
      if (!dialog.open || token !== p.seq) return;
      if (!ch.downloaded || ch.url !== row.url || !ch.revision) throw Error(ch.reason || '本地正文无法确认，请重新选章。');
      const lines = readableLines(ch);
      if (saved && (ch.revision !== saved.revision || saved.paragraph >= lines.length))
        throw Error('原章节正文已变化，请重新选择要读的章节。');
      const anchor = {index:ch.index, chapter_url:ch.url, revision:ch.revision,
        paragraph:saved?.paragraph ?? -1, fraction:saved?.fraction ?? 0};
      p.article.replaceChildren(render(ch, key, lines));
      p.chapter = ch; p.anchor = anchor; p.markOnShow = mark; p.pct = pct;
      p.toc.value = ch.url; p.notice.textContent = '';
      place(p);
    } catch (error) {
      if (dialog.open && token === p.seq) paneError(p, error.message);
    }
  }
  async function loadPane(p) {
    const key = p.key = session[p.side + '_key'], token = ++p.seq;
    p.chapter = p.anchor = null;
    p.article.replaceChildren();
    p.el.querySelector('h3').textContent = p.side === 'left' ? '左书' : '右书';
    p.el.querySelector('small').textContent = '';
    p.toc.replaceChildren(new Option('选择章节', ''));
    p.toc.disabled = true;
    p.notice.textContent = key ? '正在读取目录…' : '选择第二本书或另一个版本开始对读。';
    if (!key) return;
    try {
      const book = await requestJSON(bookPath(key));
      if (!dialog.open || token !== p.seq) return;
      p.el.querySelector('h3').textContent = book.name;
      const edition = p.el.querySelector('small');
      edition.textContent = identity(book); edition.title = book.key;
      requestJSON('/api/edition-links?' + new URLSearchParams({kind:'novel', key})).then(group => {
        for (const row of group.editions) labels.set(row.key, row.label);
        if (p.key === key) edition.textContent = identity(book);
      }).catch(() => {}); // Version labels are optional; local text remains readable.
      const counts = new Map();
      for (const row of book.chapters) counts.set(row.url, (counts.get(row.url) || 0) + 1);
      p.rows = book.chapters.filter(row => row.downloaded && row.url && counts.get(row.url) === 1);
      const options = document.createDocumentFragment();
      for (const row of p.rows) options.append(new Option(row.index + ' · ' + row.name, row.url));
      p.toc.append(options); p.toc.disabled = !p.rows.length;
      if (!p.rows.length) throw Error('本书暂无可唯一定位的本地章节。');
      const stored = Object.hasOwn(session.positions, key);
      const saved = stored ? session.positions[key] : (entry?.key === key ? entry.position : null);
      let row, pct = null;
      if (saved) row = p.rows.find(item => item.url === saved.chapter_url);
      else {
        const pos = await requestJSON(bookPath(key) + '/progress');
        if (!dialog.open || token !== p.seq) return;
        if (!pos.needs_selection) row = pos.idx || pos.chapter_url
          ? p.rows.find(item => pos.chapter_url ? item.url === pos.chapter_url : item.index === pos.idx) : p.rows[0];
        if (pos.idx && row) pct = pos.pct || 0;
      }
      if (!row) throw Error('原章节已移除、缺正文或无法唯一定位，请重新选章。');
      await chapter(p, row, saved, pct, !stored);
    } catch (error) {
      if (dialog.open && token === p.seq) paneError(p, error.message);
    }
  }
  async function start() {
    const token = ++generation;
    session = null; dirty.clear(); conflict = false;
    status.textContent = '正在读取对读记录…'; recovery.hidden = true;
    for (const p of Object.values(panes)) {
      ++p.seq; paneError(p, ''); p.toc.disabled = true;
    }
    try {
      const state = await requestJSON(endpoint);
      if (token !== generation || !dialog.open) return;
      session = state; activeSide(state.active); status.textContent = '';
      await Promise.all(Object.values(panes).map(loadPane));
    } catch (error) {
      if (token === generation && dialog.open) report(error);
    }
  }

  const search = picker.querySelector('input'), rows = picker.querySelector('ul'), more = picker.querySelector('[data-more]');
  function showCandidates() {
    const query = search.value.trim().toLocaleLowerCase();
    const filtered = candidates.filter(b => [b.name, b.label, b.author, b.source_uid, b.key]
      .join(' ').toLocaleLowerCase().includes(query));
    rows.replaceChildren(); more.hidden = filtered.length <= limit;
    picker.querySelector('[role=status]').textContent = filtered.length ? '' : '没有匹配的可读作品。';
    for (const b of filtered.slice(0, limit)) {
      const item = document.createElement('li'), button = document.createElement('button'), detail = document.createElement('small');
      button.type = 'button'; button.className = 'btn'; button.textContent = b.name;
      detail.textContent = [b.related && '已关联版本', identity(b)].filter(Boolean).join(' · ');
      button.title = b.key; button.append(detail); item.append(button); rows.append(item);
      button.onclick = () => changePair({[pickerSide + '_key']:b.key, active:pickerSide});
    }
  }
  async function choose(side) {
    if (!session || transition || picker.open) return;
    const token = ++pickerSeq;
    picker.querySelector('[data-swap]').hidden = !session.right_key;
    pickerSide = side; candidates = []; search.value = ''; limit = 50; rows.replaceChildren(); more.hidden = true;
    picker.querySelector('h2').textContent = '选择' + (side === 'left' ? '左书' : '右书');
    picker.querySelector('[role=status]').textContent = '正在读取书库…';
    picker.showModal(); search.focus();
    const other = session[side === 'left' ? 'right_key' : 'left_key'];
    try {
      const [list, group] = await Promise.all([requestJSON('/api/books'),
        requestJSON('/api/edition-links?' + new URLSearchParams({kind:'novel', key:other || KEY})).catch(() => ({editions:[]}))]);
      if (!picker.open || pickerSeq !== token) return;
      const codes = new Set();
      for (const book of list.books) {
        const code = book.key.slice(-8);
        if (codes.has(code)) ambiguousCodes.add(code);
        codes.add(code);
      }
      for (const row of group.editions) labels.set(row.key, row.label);
      const members = new Map(group.editions.map(e => [e.key,e]));
      candidates = list.books.filter(b => b.key !== other && b.key !== session[side + '_key'] && b.done > 0)
        .map(b => ({...b, related:members.has(b.key), label:members.get(b.key)?.label || ''}))
        .sort((a,b) => Number(b.related) - Number(a.related) || a.name.localeCompare(b.name) || a.key.localeCompare(b.key));
      showCandidates();
    } catch (error) {
      if (picker.open && token === pickerSeq) picker.querySelector('[role=status]').textContent = error.message;
    }
  }
  async function changePair(changes) {
    if (transition) return;
    transition = true;
    picker.inert = true;
    try {
      for (const p of Object.values(panes)) remember(p);
      await flush();
      await enqueue(() => write(changes));
      picker.close();
      for (const p of Object.values(panes)) if (p.key !== session[p.side + '_key']) loadPane(p);
      activeSide(session.active);
    } catch (error) { picker.close(); report(error, () => changePair(changes)); }
    finally { transition = false; picker.inert = false; }
  }
  search.oninput = () => { limit = 50; showCandidates(); };
  more.onclick = () => { limit += 50; showCandidates(); };
  picker.querySelector('[data-swap]').onclick = () => changePair({
    left_key:session.right_key, right_key:session.left_key, active:active === 'left' ? 'right' : 'left'
  });
  picker.querySelector('[data-cancel]').onclick = () => picker.close();
  picker.oncancel = event => { if (transition) event.preventDefault(); };
  function switchSide(side) {
    if (!session || transition || active === side) return;
    if (!session[side + '_key']) { choose(side); return; }
    remember(panes[active]); activeSide(side); schedule();
  }
  for (const p of Object.values(panes)) {
    p.el.querySelector('[data-choose]').onclick = () => choose(p.side);
    p.toc.onchange = () => {
      const row = p.rows?.find(item => item.url === p.toc.value);
      if (row) { remember(p); chapter(p, row, null, null, true); }
    };
    p.article.onscroll = () => remember(p);
    const activate = () => { if (p.key && !compact.matches) switchSide(p.side); };
    p.el.addEventListener('focusin', activate);
    p.article.addEventListener('wheel', activate, {passive:true});
    p.article.addEventListener('pointerdown', activate);
    new ResizeObserver(() => place(p)).observe(p.article);
  }
  for (const tab of dialog.querySelectorAll('[data-side]')) tab.onclick = () => switchSide(tab.dataset.side);
  compact.onchange = () => { for (const p of Object.values(panes)) place(p); };
  function end() {
    clearTimeout(timer); ++generation;
    for (const p of Object.values(panes)) { ++p.seq; p.chapter = null; p.article.replaceChildren(); }
    dirty.clear(); session = null; entry = null; dialog.close();
  }
  async function close() {
    if (transition) return;
    transition = true;
    try {
      for (const p of Object.values(panes)) remember(p);
      await flush(); end();
    } catch (error) { report(error); }
    finally { transition = false; }
  }
  find('[data-close]').onclick = close;
  dialog.oncancel = event => { if (event.target === dialog) { event.preventDefault(); close(); } };
  find('[data-retry]').onclick = () => retrySave().catch(report);
  find('[data-discard]').onclick = async () => { await writes; end(); };
  find('[data-reload]').onclick = async () => { await writes; clearTimeout(timer); start(); };
  document.getElementById('parallel-open').onclick = () => {
    const current = readerLayout.capture(), ch = displayedChapter;
    entry = null;
    if (current && ch?.url && ch.revision) {
      const line = current.paragraph < 0 ? ch.name : displayedRawLines[current.paragraph];
      const ratio = current.fraction ?? (current.offset || 0) / Math.max(1, line?.length || 0);
      entry = {key:KEY, position:{index:ch.index, chapter_url:ch.url, revision:ch.revision,
        paragraph:current.paragraph, fraction:Math.round(1000 * Math.max(0, Math.min(1, ratio)))}};
    }
    document.getElementById('m-mask').click();
    dialog.showModal(); start();
  };
  function leaving() {
    if (!dialog.open || !session || conflict) return;
    for (const p of Object.values(panes)) remember(p);
    flush().catch(report);
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) leaving(); });
  window.addEventListener('pagehide', leaving);
})();
