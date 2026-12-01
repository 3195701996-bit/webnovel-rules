function bindSourceMigration(work, refreshHistory) {
  const dialog = document.querySelector('#source-migration'), opener = document.querySelector('#source-migration-open');
  const el = selector => dialog.querySelector(selector);
  const rows = el('[data-rows]'), form = el('[data-search]'), status = el('[role=status]');
  const drafts = new Map();
  let previous, revision, query, offsets, next, reading, oldPosition, writing = false;

  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }
  function api(action, body, signal) {
    return requestJSON('/api/manga/source-migration/' + action, {method:'POST', body:{work, ...body}, signal});
  }
  function chosen() { return [...drafts.values()].filter(d => d.read || d.position); }
  function count() {
    const active = chosen(), cursor = active.find(d => d.position);
    el('[data-count]').textContent = '已选 ' + active.filter(d => d.read).length + ' 条已读记录。' +
      (cursor ? '将更新续读位置。' : '保留目标现有续读位置。');
    el('[data-review]').disabled = !active.length;
  }
  function rowControls(row) {
    const box = document.createElement('fieldset');
    box.append(element('legend', (row.name || row.id || '无话名') + (row.cursor ? ' · 原续读话' : '')));
    if (row.id) box.append(element('small', '原话标识 · ' + row.id));
    if (!row.candidates.length) {
      box.append(element('p', '没有可核对的目标话，此条保留在原作。'));
      return box;
    }
    const select = document.createElement('select'), label = element('label','目标话');
    select.add(new Option('请选择候选话',''));
    for (const c of row.candidates) {
      const match = c.match === 'exact' ? '名称相同' : '同号异名，需复核';
      select.add(new Option([match, '目录第 ' + c.index + ' 项', c.name, c.group].filter(Boolean).join(' · '), c.id));
    }
    label.append(select);
    box.append(label);
    const read = document.createElement('input'), readLabel = element('label','');
    read.type = 'checkbox';
    readLabel.append(read, '迁入这条已读记录');
    if (row.read) box.append(readLabel);
    const mode = document.createElement('select'), modeLabel = element('label','续读位置');
    mode.add(new Option('保留目标现有位置',''));
    mode.add(new Option('迁到目标话开头','start'));
    mode.add(new Option('迁到原页码','previous'));
    modeLabel.append(mode);
    if (row.cursor) box.append(modeLabel);
    const note = element('small','');
    box.append(note);
    const draft = drafts.get(row.old_id);
    if (draft) {
      select.value = draft.target.id;
      read.checked = draft.read;
      mode.value = draft.position;
    }
    function sync() {
      const target = row.candidates.find(c => c.id === select.value);
      read.disabled = mode.disabled = !target;
      mode.options[2].disabled = !target?.can_keep_page;
      if (mode.value === 'previous' && !target?.can_keep_page) mode.value = '';
      note.textContent = target && row.cursor && !target.can_keep_page ? '目标无法核实原页码，可选择话首。' : '';
      if (target) drafts.set(row.old_id, {row, target, read:read.checked, position:mode.value});
      else drafts.delete(row.old_id);
      count();
    }
    select.onchange = () => { read.checked = false; mode.value = ''; sync(); };
    read.onchange = mode.onchange = sync;
    sync();
    return box;
  }

  function oldRow(record) {
    const item = document.createElement('article'), choose = element('button','选择原作');
    item.append(element('strong',record.title),element('p',[record.work.source,record.work.key,record.chapter,record.position].filter(Boolean).join(' · ')),choose);
    choose.onclick = () => {
      previous = record.work;
      resetSelection();
      load();
    };
    return item;
  }
  function resetSelection() {
    drafts.clear();
    revision = null;
    query = '';
    offsets = [0];
  }
  function hideChoices() {
    for (const key of ['search-area','confirm','count','review','retry']) el('[data-' + key + ']').hidden = true;
  }
  async function load() {
    reading?.abort();
    const controller = reading = new AbortController();
    const offset = offsets.at(-1);
    hideChoices();
    el('[data-editions]').hidden = true;
    rows.replaceChildren();
    el('[data-old]').hidden = !previous;
    status.textContent = previous ? '正在核对缓存目录…' : '正在查找其他来源的记录…';
    try {
      const data = await api(previous ? 'preview':'history', {
        ...(previous ? {previous} : {}),query,offset,limit:30}, controller.signal);
      if (controller.signal.aborted || !dialog.open) return;
      if (!data.ok) throw Error(data.error || '未能读取记录');
      let message = '';
      if (previous) {
        if (revision && revision !== data.revision) {
          drafts.clear();
          message = '目录或进度已变化，已清除旧选择，请重新核对。';
        }
        revision = data.revision;
        const describe = item => item ? [item.chapter,item.position].filter(Boolean).join(' · ') : '暂无续读位置';
        oldPosition = data.old?.position || '';
        el('[data-from]').textContent = '原作 · ' + data.old_title + '（' + previous.source + ' / ' + previous.key + '） · ' + describe(data.old);
        el('[data-current]').textContent = '目标现有位置 · ' + describe(data.current);
        el('[data-editions]').hidden = false;
        el('[data-count]').hidden = el('[data-review]').hidden = false;
      }
      const fragment = document.createDocumentFragment();
      for (const item of data.items) fragment.append(previous ? rowControls(item) : oldRow(item));
      rows.replaceChildren(fragment);
      count();
      next = data.next_offset;
      form.elements.query.value = query;
      el('[data-query-label]').textContent = previous ? '查找原话' : '查找原作或来源';
      el('[data-range]').textContent = data.items.length ? '显示 ' + (offset+1) + '–' + (offset+data.items.length) + '，共 ' + data.total + ' 条'
        : (previous ? '没有符合条件的原话记录。' : '没有符合条件的其他来源记录。');
      el('nav').hidden = offsets.length === 1 && next == null;
      el('[data-prev]').disabled = offsets.length === 1;
      el('[data-next]').disabled = next == null;
      el('[data-search-area]').hidden = false;
      status.textContent = message;
      form.elements.query.focus();
    } catch (error) {
      if (controller.signal.aborted || !dialog.open) return;
      status.textContent = error.message;
      el('[data-retry]').hidden = false;
      el('[data-retry]').focus();
    }
  }
  form.onsubmit = e => { e.preventDefault(); query = form.elements.query.value.trim(); offsets = [0]; load(); };
  el('[data-next]').onclick = () => { if (next != null) { offsets.push(next); load(); } };
  el('[data-prev]').onclick = () => { if (offsets.length > 1) { offsets.pop(); load(); } };
  el('[data-old]').onclick = () => { previous = null; resetSelection(); load(); };
  el('[data-edit]').onclick = el('[data-retry]').onclick = load;
  el('[data-review]').onclick = () => {
    const active = chosen(), seen = new Set();
    for (const d of active) {
      if (seen.has(d.target.id)) { status.textContent = '多条原话选中了同一目标话，请分别核对。'; return; }
      seen.add(d.target.id);
    }
    hideChoices();
    const list = document.createDocumentFragment();
    for (const d of active) {
      const actions = [d.read && '加入已读', d.position && (d.position === 'previous' ? '续读原页码 · ' + oldPosition : '续读话首')];
      list.append(element('li', (d.row.name || d.row.id) + ' → 目录第 ' + d.target.index + ' 项 · ' + d.target.name +
        (d.target.group ? ' · ' + d.target.group : '') + '（' + actions.filter(Boolean).join('、') + '）'));
    }
    el('ul').replaceChildren(list);
    status.textContent = active.some(d => d.position) ? '' : '目标续读位置将保留。';
    el('[data-confirm]').hidden = false;
    el('h3').focus();
  };
  el('[data-apply]').onclick = async () => {
    if (writing || el('[data-confirm]').hidden) return;
    const active = chosen(), cursor = active.find(d => d.position);
    const mapping = d => ({old_id:d.row.old_id,chapter_id:d.target.id});
    writing = true;
    hideChoices();
    el('[data-old]').hidden = true;
    el('[data-close]').disabled = true;
    status.textContent = '正在重新核对并迁入…';
    try {
      const result = await api('apply',{previous,revision,selected:active.filter(d=>d.read).map(mapping),
        cursor:cursor ? {...mapping(cursor),position:cursor.position} : null});
      if (!result.ok) throw Error(result.error || '未能确认迁移结果');
      status.textContent = '已迁入所选的 ' + result.selected_count + ' 条已读记录。' +
        (result.cursor_updated ? '目标续读位置已更新。' : '已保留目标续读位置。');
      refreshHistory();
    } catch (error) {
      status.textContent = error.message + '。请重新读取并核对。';
      el('[data-old]').hidden = el('[data-retry]').hidden = false;
    } finally {
      resetSelection();
      el('[data-editions]').hidden = true;
      writing = false;
      el('[data-close]').disabled = false;
      (el('[data-retry]').hidden ? el('[data-close]') : el('[data-retry]')).focus();
    }
  };
  opener.onclick = () => { previous = null; resetSelection(); dialog.showModal(); load(); };
  el('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('cancel', e => { if (writing) e.preventDefault(); });
  dialog.addEventListener('close', () => { if (!dialog.open) reading?.abort(); });
  return (title, available) => {
    opener.hidden = !available;
    el('[data-target]').textContent = '目标 · ' + title + '（' + work.source + ' / ' + work.key + '）';
  };
}
