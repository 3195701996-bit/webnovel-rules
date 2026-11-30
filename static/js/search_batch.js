// The picker takes a snapshot of the displayed page. Later stream events can update
// the search grid without changing the editions the user is reviewing or submitting.
function mountSearchBatch(kind, results, rememberResults) {
  const novel = kind === 'novel';
  const opener = $('#batch-open');
  const notice = $('#batch-notice');
  const dialog = document.createElement('dialog');
  dialog.className = 'search-batch';
  dialog.setAttribute('aria-labelledby', 'batch-title');
  dialog.innerHTML = `
    <header><h2 id="batch-title">批量收藏</h2>
      <button class="btn" type="button" data-close>取消</button></header>
    <p class="batch-hint">选择要收藏的版本。范围为打开时本页已显示的结果。</p>
    <label class="batch-all"><input type="checkbox" data-all>全选当前范围
      <span data-count role="status"></span></label>
    <div class="batch-versions" role="group" aria-label="搜索结果版本"></div>
    <form>
      <label>收藏位置<select required data-destination></select></label>
      <label hidden>新分组名称<input data-name maxlength="48" autocomplete="off"></label>
      <p class="batch-error" role="alert"></p>
      <footer><button class="btn" type="button" data-reload hidden>刷新分组</button>
        <button class="btn primary" type="submit">确认收藏</button></footer>
    </form>`;
  document.body.append(dialog);
  const part = selector => dialog.querySelector(selector);
  const list = part('.batch-versions'), all = part('[data-all]'), count = part('[data-count]');
  const destination = part('select'), name = part('[data-name]'), error = part('[role=alert]');
  const submit = part('[type=submit]'), cancel = part('[data-close]'), reload = part('[data-reload]');
  let entries = [], checks = [], busy = false, loading = false, generation = 0;

  function snapshot() {
    const unique = new Map();
    for (const card of results.children) {
      const group = card._searchGroup;
      if (!group) continue;
      const sources = group.sources?.length ? group.sources : [group];
      for (const source of sources) {
        const uid = novel ? source.source_uid : source.source;
        const id = novel ? source.book_url : source.id;
        if (!uid || id == null || id === '') continue;
        const key = JSON.stringify([uid, String(id)]);
        if (unique.has(key)) continue;
        const single = sources.length === 1 ? group : null;
        const meta = editionQuery({}, source, single);
        const title = (novel ? source.name || group.name : source.title || group.title) || String(id);
        const item = {kind, source:uid, title, author:meta.get('author') || '', tags:meta.getAll('tags')};
        if (novel) Object.assign(item, {key:'', url:id});
        else Object.assign(item, {key:String(id), local:false});
        const cover = source.cover || single?.cover;
        if (cover) item.cover = cover;
        unique.set(key, {item, sourceName:source.source_name || uid});
      }
    }
    return [...unique.values()];
  }

  function updateControls() {
    const n = checks.filter(input => input.checked).length;
    count.textContent = `已选 ${n} / ${entries.length} 个版本`;
    all.checked = n > 0 && n === entries.length;
    all.indeterminate = n > 0 && n < entries.length;
    const creating = destination.value === 'create';
    name.parentElement.hidden = !creating;
    name.required = creating;
    submit.disabled = busy || loading || !n || !destination.value || (creating && !name.value.trim());
    submit.textContent = busy ? '正在收藏…' : '确认收藏';
    list.inert = all.disabled = name.disabled = cancel.disabled = reload.disabled = busy;
    destination.disabled = busy || loading;
  }

  function renderVersions(checked) {
    list.replaceChildren();
    checks = [];
    for (const [i, entry] of entries.entries()) {
      const {item, sourceName} = entry;
      const row = document.createElement('div');
      const label = document.createElement('label');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = checked.has(i);
      checks.push(check);
      const identity = novel ? item.url : item.key;
      const link = document.createElement('a');
      const query = novel ? {source_uid:item.source, book_url:item.url, name:item.title} :
        {source:item.source, id:item.key};
      link.href = (novel ? '/novel_detail?' : '/manga_detail?') + editionQuery(query, item);
      link.textContent = '详情';
      link.setAttribute('aria-label', `查看《${item.title}》${sourceName}版本详情（${identity}）`);
      link.onclick = event => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        rememberResults();
        if (novel) {
          const group = Array.from(results.children, card => card._searchGroup)
            .find(g => g?.sources?.some(s => s.source_uid === item.source && s.book_url === item.url));
          try { sessionStorage.setItem('novel_detail_sources', JSON.stringify(group?.sources || [])); } catch {}
        }
        // History state belongs to this search entry, including its page and filters.
        const draft = {entries, checked:checks.flatMap((c, j) => c.checked ? [j] : []),
          destination:destination.value, name:name.value, scroll:list.scrollTop, focus:i};
        history.replaceState({...history.state, batchReturn:draft}, '');
      };
      const text = document.createElement('span');
      const title = document.createElement('strong');
      title.textContent = item.title;
      const meta = document.createElement('small');
      meta.textContent = [sourceName, item.author].filter(Boolean).join(' · ');
      const identifier = document.createElement('small');
      identifier.className = 'batch-id';
      identifier.textContent = identity;
      text.append(title, meta, identifier);
      label.append(check, text);
      row.append(label, link);
      list.append(row);
    }
  }

  async function manualGroups() {
    const data = await requestJSON('/api/shelves?manual_only=1');
    if (!Array.isArray(data.groups)) throw new Error(data.error || '分组列表无效');
    return data.groups.filter(g => g.id && !g.hidden && !g.rule);
  }

  async function loadGroups(preferred = destination.value) {
    const token = ++generation;
    loading = true;
    reload.hidden = true;
    error.textContent = '';
    destination.replaceChildren(new Option('正在读取分组…', ''));
    updateControls();
    let groups = [];
    try {
      groups = await manualGroups();
    } catch (err) {
      if (token !== generation) return;
      error.textContent = err.message;
      reload.hidden = false;
    }
    if (token !== generation) return;
    destination.replaceChildren(new Option('请选择收藏位置', ''));
    if (!novel) destination.add(new Option('漫画收藏并追更', 'favorite'));
    for (const group of groups) destination.add(new Option(group.name, 'group:' + group.id));
    destination.add(new Option('新建普通分组…', 'create'));
    destination.value = preferred || '';
    loading = false;
    updateControls();
  }

  function open(draft) {
    entries = draft?.entries || snapshot();
    if (!entries.length) { notice.textContent = '当前结果没有可收藏的版本。'; return; }
    renderVersions(new Set(draft?.checked));
    name.value = draft?.name || '';
    dialog.showModal();
    loadGroups(draft?.destination || '');
    if (draft) {
      list.children[draft.focus]?.querySelector('a').focus({preventScroll:true});
      list.scrollTop = draft.scroll;
    } else all.focus();
  }

  opener.onclick = () => open();
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  dialog.onclose = () => {
    ++generation;
    entries = []; checks = [];
    list.replaceChildren();
    if (history.state?.batchReturn) history.replaceState({...history.state, batchReturn:null}, '');
    opener.focus({preventScroll:true});
  };
  all.onchange = () => {
    for (const check of checks) check.checked = all.checked;
    updateControls();
  };
  list.onchange = name.oninput = destination.onchange = updateControls;
  reload.onclick = () => loadGroups();
  part('form').onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const items = entries.filter((_, i) => checks[i].checked).map(entry => entry.item);
    let value = destination.value;
    busy = true;
    error.textContent = '';
    updateControls();
    try {
      if (value === 'create') {
        const groupName = name.value.trim();
        const created = await requestJSON('/api/shelves', {method:'POST', body:{op:'create', name:groupName}});
        if (!created.ok || !created.id) throw new Error(created.error || '创建分组失败');
        // Creation can return an existing (possibly hidden) group with the same name.
        const available = (await manualGroups()).find(group => group.id === created.id);
        if (!available) throw new Error('同名分组当前不可加入，请换一个名称。');
        value = 'group:' + available.id;
        if (![...destination.options].some(option => option.value === value)) {
          destination.add(new Option(available.name, value));
        }
        destination.value = value;
        updateControls();
      }
      const target = value === 'favorite' ? {favorite:true} : {id:value.slice('group:'.length)};
      const data = await requestJSON('/api/shelves/batch', {method:'POST', body:{...target, items}});
      if (!data.ok || ![data.added, data.existing, data.total].every(n => Number.isInteger(n) && n >= 0) ||
          data.added + data.existing !== data.total) throw new Error(data.error || '收藏结果无法确认，请重试');
      notice.textContent = `${destination.selectedOptions[0].text} · 新增 ${data.added}，已有 ${data.existing}，共 ${data.total} 个版本。`;
      dialog.close();
    } catch (err) {
      error.textContent = err.message;
      reload.hidden = false;
    } finally {
      busy = false;
      updateControls();
    }
  };

  if (history.state?.batchReturn) open(history.state.batchReturn);
}
