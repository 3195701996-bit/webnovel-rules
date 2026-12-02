function bindOfflineDictionary() {
  const panel = document.querySelector('#word-dictionary');
  const chip = document.querySelector('#dictionary-selection');
  const el = selector => panel.querySelector(selector);
  const search = el('[data-search]'), form = el('[data-import]');
  const chosen = search.elements.dictionary, word = search.elements.word;
  const status = el('[data-status]'), notice = el('[data-manage-status]');
  const list = el('[data-installed]'), results = el('[data-results]'), next = el('[data-next]');
  const api = '/api/offline-dictionaries';
  let catalog = [], connected = false, busy = false, selected = '', originalRange;
  let sourceSelection, bookKey, sourceWord;
  const saveWord = el('[data-save-word]'), savedWordStatus = el('[data-save-status]');
  saveWord.onclick = async () => {
    const item = sourceWord;
    if (!item) return;
    saveWord.disabled = true;
    try {
      const response = await fetch('/api/books/' + encodeURIComponent(bookKey) + '/vocabulary', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(item)});
      const data = await response.json();
      if (!response.ok || !data.ok) throw Error(data.error || '生词保存失败，请重试。');
      if (sourceWord === item) savedWordStatus.textContent = data.created ? '已收藏这个词和原句。' : '这处原句已在生词本中。';
    } catch (e) {
      if (sourceWord === item) { savedWordStatus.textContent = e.message; saveWord.disabled = false; }
    }
  };
  let generation = 0, nextOffset = null, lastQuery, refreshGeneration = 0;

  async function request(path, options) {
    let response;
    try { response = await fetch(api + path, {cache:'no-store', ...options}); }
    catch (_) { throw Object.assign(Error('无法连接本机书库'), {offline:true}); }
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) throw Error(data.error || '无法读取词典，请重新连接书库');
    return data;
  }
  function updateSelection(blocked) {
    const sel = getSelection(), body = document.querySelector('#paper .body');
    const range = sel.rangeCount === 1 && !sel.isCollapsed ? sel.getRangeAt(0) : null;
    const text = !blocked && body && range && body.contains(range.startContainer) &&
      body.contains(range.endContainer) ? sel.toString().trim() : '';
    const valid = text.length <= 510 && text.length > 0 && [...text].length <= 255;
    chip.hidden = !valid;
    if (valid) { selected = text; originalRange = range.cloneRange(); }
    return valid;
  }
  function button(parent, label, action) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = label;
    b.onclick = () => manage(action);
    parent.append(b);
  }
  function copy(dict) {
    return offlineDictionaryCache.save(dict, offset => request('/' + dict.id + '/entries?offset=' + offset));
  }
  function render(copies) {
    const selectedId = chosen.value;
    chosen.replaceChildren(new Option('全部词典',''));
    list.replaceChildren();
    for (const d of catalog) {
      const saved = copies.find(c => c.id === d.id);
      const dup = catalog.some(other => other.id !== d.id && other.name === d.name);
      const title = d.name + (dup ? ' · ' + d.id.slice(0,8) : '');
      chosen.add(new Option(title,d.id));
      const li = document.createElement('li');
      const text = document.createElement('p');
      text.textContent = title + ' · ' + d.word_count + ' 条' +
        (saved?.ready ? ' · 此浏览器可离线查阅' : saved ? ' · 本机副本未完成' : '');
      li.append(text);
      if (connected && !saved?.ready) button(li, '保存到此浏览器', async () => {
        await copy(d); return '本机副本已保存';
      });
      if (saved) button(li, '清除此浏览器副本', async () => {
        await offlineDictionaryCache.remove(d.id); return '已清除本机副本';
      });
      if (connected) button(li, '删除词典', async () => {
        if (!confirm('从书库删除“' + title + '”和此浏览器的副本？')) return '';
        await request('/'+d.id, {method:'DELETE'});
        try { await offlineDictionaryCache.remove(d.id); }
        catch (_) { return '书库词典已删除，此浏览器的副本暂时无法清理'; }
        return '词典已删除';
      });
      list.append(li);
    }
    if (catalog.some(d => d.id === selectedId)) chosen.value = selectedId;
  }
  async function refresh() {
    const turn = ++refreshGeneration;
    let copies = [], copyError = '';
    try { copies = await offlineDictionaryCache.catalog(); }
    catch (_) { copyError = '此浏览器的离线存储不可用。'; }
    let remote;
    try { remote = (await request('')).dictionaries; }
    catch (e) { if (!e.offline) throw e; }
    if (turn !== refreshGeneration) return;
    connected = Boolean(remote);
    if (connected) {
      for (const c of copies) {
        if (c.ready && !remote.some(d => d.id === c.id)) await offlineDictionaryCache.remove(c.id);
      }
    }
    catalog = remote || copies;
    render(copies);
    notice.textContent = copyError + (connected ? (catalog.length ? '' : '尚未安装词典') : '书库已断开，仅可查本机副本。');
    if (!catalog.length) el('[data-manage]').open = true;
  }
  async function lookup(append = false) {
    const q = word.value.trim(), id = chosen.value, turn = ++generation;
    const offset = append ? nextOffset : 0;
    if (!append) results.replaceChildren();
    next.hidden = true;
    if (!q || [...q].length > 255) { status.textContent = '请选取 1 至 255 个字符'; return; }
    if (append && (lastQuery?.q !== q || lastQuery.id !== id)) return lookup();
    if (!append) lastQuery = {q,id};
    status.textContent = '正在查词…';
    try {
      const params = new URLSearchParams({q,offset});
      if (id) params.set('id',id);
      let data, local = false;
      try { data = await request('/lookup?' + params); }
      catch (e) {
        if (!e.offline) throw e;
        data = await offlineDictionaryCache.lookup(q,id,offset); local = true;
      }
      if (turn !== generation || !panel.open) return;
      if (append && lastQuery.local !== undefined && lastQuery.local !== local) return lookup();
      lastQuery.local = local;
      for (const item of data.results) {
        const row = document.createElement('li'), title = document.createElement('strong'), body = document.createElement('p');
        title.textContent = item.word + ' · ' + item.dictionary_name;
        body.textContent = item.definition;
        row.append(title,body); results.append(row);
      }
      nextOffset = data.next_offset;
      next.hidden = nextOffset === null;
      status.textContent = (local ? '此浏览器离线副本 · ' : '') +
        (results.children.length ? '已显示 ' + results.children.length + ' 条释义' : '未找到“' + q + '”');
    } catch (e) { if (turn === generation) status.textContent = e.message; }
  }
  async function manage(action) {
    if (busy) return;
    busy = true; notice.textContent = '正在处理…';
    try {
      const message = await action();
      await refresh();
      if (message) notice.textContent = message;
      if (panel.open) await lookup();
    } catch (e) { notice.textContent = e.message; }
    finally { busy = false; }
  }
  form.onsubmit = event => {
    event.preventDefault();
    const files = [...form.elements.files.files], keep = form.elements.copy.checked;
    manage(async () => {
      const body = new FormData();
      files.forEach(f => body.append('files',f));
      const data = await request('/import',{method:'POST',body});
      let message = data.created ? '词典已导入' : '书库已有这部词典';
      if (keep) {
        try { await copy(data.dictionary); message += '，本机副本已保存'; }
        catch (e) { message += '。本机副本未保存，可重试：' + e.message; }
      }
      form.elements.files.value = '';
      return message;
    });
  };
  el('[data-refresh]').onclick = () => manage(async () => '');
  search.onsubmit = e => { e.preventDefault(); lookup(); };
  chosen.onchange = () => lookup();
  word.oninput = () => { saveWord.hidden = !sourceWord || word.value !== selected; generation++; next.hidden = true; results.replaceChildren(); status.textContent = ''; };
  next.onclick = () => lookup(true);
  chip.onmousedown = e => e.preventDefault();
  async function open() {
    if (!selected || panel.open) return;
    ++generation;
    results.replaceChildren();
    next.hidden = true;
    status.textContent = '正在读取词典…';
    word.value = selected;
    const point = sourceSelection?.();
    sourceWord = point?.quote && point.start.paragraph === point.end.paragraph && [...point.quote].length <= 255
      ? {url:point.url, revision:point.chapter_revision, paragraph:point.start.paragraph,
         start:point.start.offset, quote:point.quote} : null;
    saveWord.hidden = !sourceWord;
    saveWord.disabled = false;
    savedWordStatus.textContent = '';
    chip.parentElement.hidden = true;
    panel.showModal(); word.focus({preventScroll:true});
    try { await refresh(); if (panel.open) await lookup(); }
    catch (e) { status.textContent = e.message; }
  }
  chip.onclick = open;
  document.addEventListener('keydown', e => {
    if (!e.defaultPrevented && !e.repeat && !e.ctrlKey && !e.metaKey && e.altKey && e.shiftKey &&
        e.code === 'KeyD' && !e.isComposing && !e.target.closest?.('input,textarea,select,[contenteditable=true]') &&
        !document.querySelector('dialog[open],#m-sheet.open') && updateSelection(false)) { e.preventDefault(); open(); }
  });
  el('[data-close]').onclick = () => panel.close();
  panel.addEventListener('close', () => {
    ++generation; ++refreshGeneration;
    if (originalRange && document.querySelector('#paper .body')?.contains(originalRange.commonAncestorContainer)) {
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(originalRange);
    }
    originalRange = null;
  });
  return {updateSelection, setSourceSelection(key, provider) {
    bookKey = key; sourceSelection = provider;
    el('[data-vocabulary]').href = '/vocabulary?book=' + encodeURIComponent(key);
  }};
}
