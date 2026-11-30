// Shared location responses use Unicode code points. DOM text ranges use UTF-16.
function bindNovelLocations({key, visible, read, beginJump, getHanMode, getAliasRules}) {
  const dialog = document.querySelector('#novel-locations');
  const input = dialog.querySelector('input');
  const rows = dialog.querySelector('.locations-list');
  const status = dialog.querySelector('[role=status]');
  const more = dialog.querySelector('.locations-more');
  const saveVisible = dialog.querySelector('.locations-save');
  const base = '/api/books/' + encodeURIComponent(key);
  let nextChoices = null;
  let requestId = 0, cursor = '', query = '', queryMode, queryAliases, scanned = 0, missing = 0;

  async function request(path, method = 'GET', data) {
    const response = await fetch(base + path, {method, cache:'no-store',
      headers: data ? {'Content-Type':'application/json'} : {}, body: data && JSON.stringify(data)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '操作失败，请重试');
    return result;
  }
  function action(label, fn) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'btn small'; b.textContent = label;
    b.onclick = () => run(fn);
    return b;
  }
  async function run(fn) {
    const id = ++requestId;
    try { await fn(id); } catch (error) {
      if (id === requestId) status.textContent = error.message;
    }
  }
  function reset(message) {
    nextChoices = null; more.textContent = '继续查找'; rows.replaceChildren(); more.hidden = true; cursor = ''; status.textContent = message;
  }
  async function save(anchor, id) {
    await request('/bookmarks', 'POST', {anchor});
    if (id === requestId) await marks(id, '已保存书签');
  }
  async function choose(anchor, id, intent, continuation = '') {
    const pending = intent === 'read' ? beginJump() : () => true;
    const active = () => id === requestId && dialog.open && pending();
    const result = await request('/locations/resolve', 'POST', {anchor, read:intent === 'read', cursor:continuation});
    if (!active()) return;
    if (result.count !== 1) {
      if (!continuation) reset('');
      result.items.forEach(a => row(a, false, intent));
      status.textContent = '有 ' + result.count + ' 处相同摘录，请核对上下文 · 已列出 ' + rows.children.length + ' 处';
      nextChoices = result.next ? ticket => choose(anchor, ticket, intent, result.next) : null;
      more.textContent = '更多候选位置'; more.hidden = !nextChoices;
      return;
    }
    if (intent === 'save') await save(result.items[0], id);
    else {
      await read(result.chapter, result.items[0], active);
    }
  }
  function row(a, bookmark, intent) {
    const li = document.createElement('li');
    const label = document.createElement('strong');
    label.textContent = a.title + ' · 第 ' + (a.paragraph + 1) + ' 段';
    const excerpt = document.createElement('p');
    const hit = document.createElement('mark'); hit.textContent = a.quote;
    excerpt.append(a.before, hit, a.after);
    li.append(label, excerpt);
    if (bookmark && a.note) {
      const note = document.createElement('p'); note.textContent = a.note; li.append(note);
    }
    if (bookmark) li.append(action('编辑备注', () => {
      const field = document.createElement('textarea');
      field.maxLength = 500; field.value = a.note || ''; field.setAttribute('aria-label', '书签备注');
      const commit = action('保存备注', async id => {
        await request('/bookmarks/' + encodeURIComponent(a.id), 'POST', {note: field.value});
        if (id === requestId) await marks(id, '已保存备注');
      });
      const cancel = action('取消', id => marks(id));
      li.replaceChildren(label, excerpt, field, commit, cancel); field.focus();
    }));
    if (intent !== 'save') li.append(action('从这里阅读', id => choose(a, id, 'read')));
    if (bookmark) li.append(action('移除书签', async id => {
      await request('/bookmarks/' + encodeURIComponent(a.id), 'DELETE');
      if (id === requestId) await marks(id, '已移除书签');
    }));
    else if (intent !== 'read') li.append(action('保存书签', id => choose(a, id, 'save')));
    rows.append(li);
  }
  async function marks(id, message = '') {
    reset('正在读取书签…');
    const result = await request('/bookmarks');
    if (id !== requestId) return;
    result.items.forEach(a => row(a, true));
    status.textContent = [message, result.items.length ? result.items.length + ' 枚书签' : '本书还没有书签'].filter(Boolean).join(' · ');
  }
  async function search(id, append) {
    const mode = getHanMode();
    const aliases = getAliasRules();
    const requestedQuery = aliases.length ? input.value : input.value.trim();
    // The editor supplies the same snapshot while the active pairs are unchanged.
    if (!append || mode !== queryMode || aliases !== queryAliases || requestedQuery !== query) {
      reset('正在查找已下载正文…'); query = requestedQuery; scanned = missing = 0;
      queryMode = mode; queryAliases = aliases;
      if (!/[^\p{White_Space}\u001c-\u001f]/u.test(query)) {
        input.focus(); status.textContent = '请输入要查找的文字'; return;
      }
      // The API limit counts code points. A 120-character query can occupy 240 input units.
      if (Array.from(query).length > 120) { input.focus(); status.textContent = '每次最多查找 120 个字符'; return; }
    }
    do {
      let result;
      if (aliases.length) {
        result = await request('/text-search', 'POST', {q:query, cursor, han:mode, aliases});
      } else {
        const params = new URLSearchParams({q:query, cursor});
        if (mode !== 'original') params.set('han', mode);
        result = await request('/text-search?' + params);
      }
      if (id !== requestId) return;
      if (getHanMode() !== mode || getAliasRules() !== aliases) { reset('阅读显示已更改，请重新查找。'); return; }
      result.items.forEach(a => row(a, false));
      scanned += result.searched; missing += result.missing;
      cursor = result.next || '';
      status.textContent = '已列出 ' + rows.children.length + ' 处 · 已检查 ' + scanned + '/' + result.total +
        ' 章' + (missing ? '，其中 ' + missing + ' 章缺少本地正文' : '');
      if (result.items.length) break;
    } while (cursor);
    more.hidden = !cursor;
  }
  document.querySelector('#locations-open').onclick = () => {
    const position = visible();
    saveVisible.disabled = !position;
    saveVisible.onclick = () => run(id => save(position, id));
    dialog.showModal(); run(id => marks(id));
  };
  dialog.onclose = () => { ++requestId; };
  dialog.querySelector('.locations-close').onclick = () => dialog.close();
  dialog.querySelector('.locations-marks').onclick = () => run(id => marks(id));
  dialog.querySelector('form').onsubmit = e => { e.preventDefault(); run(id => search(id, false)); };
  more.onclick = () => run(nextChoices || (id => search(id, true)));
}
