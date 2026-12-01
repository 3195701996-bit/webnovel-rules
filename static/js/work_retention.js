// The policy and the reviewed set of chapter files have separate revisions.
function bindWorkRetention(work, reloadDetail) {
  const opener = document.getElementById('work-retention-open');
  const panel = document.getElementById('work-retention');
  const field = selector => panel.querySelector(selector);
  const form = field('form'), enabled = form.elements.enabled, keep = form.elements.keep_latest;
  const status = field('[role=status]'), list = field('[data-chapters]');
  let title = '', imported = false, preview = null, selected = new Set(), review = null;
  let busy = false, writing = false, stale = false, generation = 0;

  function size(bytes) {
    return bytes.toLocaleString() + ' 字节';
  }
  function summary(chapters) {
    return chapters.length + ' 章，共 ' + size(chapters.reduce((sum, c) => sum + c.bytes, 0));
  }
  async function request(action, method, fields) {
    const response = await fetch('/api/storage/retention/' + action, {method, cache:'no-store',
      headers:{'Content-Type':'application/json'}, body:JSON.stringify({work, ...fields}), signal:AbortSignal.timeout(30000)});
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok !== true) {
      const error = new Error(data.error || '未能完成请求。');
      error.removed = data.removed;
      error.freedBytes = data.freed_bytes;
      throw error;
    }
    return data;
  }

  function update() {
    const dirty = preview && (enabled.checked !== preview.policy.enabled || keep.valueAsNumber !== preview.policy.keep_latest);
    const editable = preview && !imported;
    form.hidden = !editable || !!review;
    enabled.disabled = !editable || busy || stale;
    keep.disabled = enabled.disabled || !enabled.checked;
    form.querySelector('button').disabled = enabled.disabled || !dirty;
    const hasPreview = editable && !dirty && preview.policy.enabled && !preview.protected_reason;
    field('[data-preview]').hidden = !hasPreview || !!review;
    field('[data-picker]').hidden = !preview?.chapters.length;
    field('[data-confirm]').hidden = !review;
    field('[data-close]').disabled = writing;
    field('[data-refresh]').hidden = !!review;
    field('[data-refresh]').disabled = busy;
    field('[data-apply]').disabled = field('[data-back]').disabled = busy;
    field('[data-all]').disabled = busy || stale || selected.size === preview?.chapters.length;
    field('[data-none]').disabled = field('[data-review]').disabled = busy || stale || !selected.size;
    field('[data-picker]').disabled = busy || stale;
    field('[data-total]').textContent = '已选 ' + summary((preview?.chapters || []).filter(c => selected.has(c.id)));
  }

  function display(data) {
    if (!Array.isArray(data.chapters) || !data.policy || data.policy_revision == null || data.revision == null)
      throw Error('预览信息不完整。');
    preview = data;
    selected = new Set(data.chapters.filter(c => selected.has(c.id)).map(c => c.id));
    enabled.checked = data.policy.enabled;
    keep.value = data.policy.keep_latest;
    const reason = field('[data-reason]');
    reason.textContent = imported ? '这部作品由本地文件导入，原件及其章节全部保留。' : data.protected_reason;
    reason.hidden = !reason.textContent || !(imported || data.policy.enabled);
    field('[data-summary]').textContent = data.protected_reason ? '' : data.chapters.length + ' 章可回收，共 ' + size(data.candidate_bytes) +
      '，保留 ' + data.kept_count + ' 章。';
    const rows = document.createDocumentFragment();
    for (const chapter of data.chapters) {
      const li = document.createElement('li'), label = document.createElement('label');
      const box = document.createElement('input'), bytes = document.createElement('small');
      box.type = 'checkbox';
      box.checked = selected.has(chapter.id);
      box.onchange = () => { if (box.checked) selected.add(chapter.id); else selected.delete(chapter.id); update(); };
      bytes.textContent = size(chapter.bytes);
      label.append(box, document.createTextNode(chapter.name), bytes);
      li.append(label);
      rows.append(li);
    }
    list.replaceChildren(rows);
    stale = false;
  }

  async function refresh(current, message = '', savedRevision) {
    stale = true;
    review = null;
    let latest;
    try { latest = await request('preview', 'POST', {}); }
    catch (error) { if (message) error.message = message + ' ' + error.message; throw error; }
    if (!current()) return;
    display(latest);
    status.textContent = savedRevision !== undefined && latest.policy_revision !== savedRevision
      ? '规则已被再次修改。请核对当前规则和预览。'
      : message || (!imported && !latest.policy.enabled ? '这部作品已排除，所有章节均保留。' : '');
  }

  async function run(mutation, action) {
    if (busy) return;
    const id = ++generation;
    const current = () => id === generation && panel.open;
    busy = true;
    writing = mutation;
    update();
    try { await action(current); }
    catch (e) {
      if (!current()) return;
      review = null;
      stale = true;
      for (const removed of Array.isArray(e.removed) ? e.removed : []) selected.delete(removed);
      if (e.removed && preview) {
        for (const [i, box] of [...list.querySelectorAll('input')].entries()) box.checked = selected.has(preview.chapters[i].id);
      }
      const partial = Array.isArray(e.removed) && e.removed.length
        ? '已回收 ' + e.removed.length + ' 章' + (Number.isSafeInteger(e.freedBytes) ? '，实际释放 ' + size(e.freedBytes) : '') + '。'
        : '';
      status.textContent = partial + e.message + ' 请刷新预览核对最新状态。';
      if (partial) reloadDetail();
    } finally {
      if (current()) {
        busy = writing = false;
        update();
        if (stale) field('[data-refresh]').focus();
      }
    }
  }

  opener.addEventListener('click', () => {
    ++generation;
    busy = writing = false;
    preview = review = null;
    selected.clear();
    list.replaceChildren();
    field('[data-reason]').hidden = true;
    field('[data-title]').textContent = title;
    status.textContent = '正在核对本机缓存…';
    panel.showModal();
    run(false, current => refresh(current));
  });
  field('[data-close]').onclick = () => panel.close();
  panel.addEventListener('cancel', e => { if (writing) e.preventDefault(); });
  panel.addEventListener('close', () => {
    if (!panel.open) { ++generation; busy = writing = false; }
  });
  field('[data-refresh]').onclick = () => run(false, current => refresh(current));
  form.oninput = () => {
    if (!enabled.checked && !keep.validity.valid) keep.value = preview.policy.keep_latest;
    update();
    status.textContent = form.querySelector('button').disabled ? '' : '保存规则后将重新生成预览。';
  };
  form.onsubmit = event => {
    event.preventDefault();
    if (!preview || busy || stale || form.hidden || !form.reportValidity()) return;
    const policy = {enabled:enabled.checked, keep_latest:keep.valueAsNumber};
    run(true, async current => {
      const saved = await request('policy', 'PUT', {revision:preview.policy_revision, policy});
      status.textContent = '规则已保存，正在重新核对本机缓存…';
      await refresh(current, policy.enabled ? '规则已保存。' : '已排除整部作品，所有章节均保留。', saved.policy_revision);
    });
  };

  function selectAll(value) {
    selected = new Set(value ? preview.chapters.map(c => c.id) : []);
    for (const box of list.querySelectorAll('input')) box.checked = value;
    update();
  }
  field('[data-all]').onclick = () => selectAll(true);
  field('[data-none]').onclick = () => selectAll(false);
  field('[data-review]').onclick = () => {
    if (stale || busy || !selected.size) return;
    review = preview.chapters.filter(c => selected.has(c.id));
    status.textContent = '';
    field('[data-confirm-total]').textContent = '将从本机回收 ' + summary(review) + '。';
    field('[data-confirm-list]').replaceChildren(...review.map(c => {
      const li = document.createElement('li');
      li.textContent = c.name + ' · ' + size(c.bytes);
      return li;
    }));
    update();
    field('[data-confirm] h3').focus();
  };
  field('[data-back]').onclick = () => { review = null; update(); field('[data-review]').focus(); };
  field('[data-apply]').onclick = () => {
    if (!review || busy || stale) return;
    const chapter_ids = review.map(c => c.id);
    run(true, async current => {
      status.textContent = '正在核对并回收所选缓存…';
      const result = await request('apply', 'POST', {revision:preview.revision, chapter_ids});
      for (const id of result.removed) selected.delete(id);
      const message = '已回收 ' + result.removed.length + ' 章，实际释放 ' + size(result.freed_bytes) + '。' +
        (selected.size ? '其余所选章节将重新核对。' : '');
      review = null;
      status.textContent = message;
      reloadDetail();
      await refresh(current, message);
    });
  };

  return (name, available, isImport) => {
    title = name;
    imported = Boolean(isImport);
    opener.hidden = !work || !available;
  };
}
