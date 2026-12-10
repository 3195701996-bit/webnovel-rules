(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const fileInput = el('backup');
  const types = Array.from(el('options').querySelectorAll('input'));
  const statuses = {imported:'已导入', unchanged:'已是最新', failed:'导入失败'};
  const pageSize = 30;
  let preview = null, page = 0, phase = 'empty', previewRequest;
  const selected = new Set();
  const outcomes = new Map();
  const sourceMap = new Map();

  function sync() {
    const ready = phase === 'review';
    const pending = phase === 'applying';
    fileInput.disabled = pending;
    el('clear').hidden = !fileInput.files.length;
    el('clear').disabled = pending;
    el('preview-again').hidden = !fileInput.files.length || phase === 'invalid';
    el('preview-again').disabled = pending || phase === 'loading';
    el('review').hidden = !preview;
    el('source-mapping').disabled = pending || phase === 'loading';
    el('source-mapping').hidden = !preview?.unmatched_sources?.length;
    if (!preview) return;
    const matched = preview.rows.filter(row => row.status === 'ready').length;
    el('counts').textContent = '共 ' + preview.rows.length + ' 部，可导入 ' + matched + ' 部，未匹配 ' +
      (preview.rows.length - matched) + ' 部。已选 ' + selected.size + ' 部。';
    el('options').disabled = !ready;
    el('select-all').disabled = !ready || matched === selected.size;
    el('select-none').disabled = !ready || !selected.size;
    el('apply').disabled = !ready || !selected.size || !types.some(input => input.checked);
    el('apply').textContent = '确认导入（' + selected.size + ' 部）';
    const pages = Math.max(1, Math.ceil(preview.rows.length / pageSize));
    el('paging').hidden = pages === 1;
    el('page-count').textContent = (page + 1) + ' / ' + pages;
    el('prev').disabled = page === 0;
    el('next').disabled = page + 1 >= pages;
  }

  function paragraph(parent, text) {
    const p = document.createElement('p');
    p.textContent = text;
    parent.append(p);
  }
  function render() {
    const choices = el('source-choices');
    choices.replaceChildren();
    for (const source of preview?.unmatched_sources || []) {
      const label = document.createElement('label');
      label.textContent = '来源 ' + (source.name || source.id) + ' ';
      const select = document.createElement('select');
      select.add(new Option('暂不指定', ''));
      for (const option of preview.source_options || []) select.add(new Option(option.name, option.id));
      select.value = sourceMap.get(source.id) || '';
      select.onchange = () => {
        if (select.value) sourceMap.set(source.id, select.value);
        else sourceMap.delete(source.id);
        selected.clear(); outcomes.clear();
        inspect();
      };
      label.append(select); choices.append(label);
    }
    const list = el('works');
    list.replaceChildren();
    if (preview) {
      for (const row of preview.rows.slice(page * pageSize, (page + 1) * pageSize)) {
        const item = document.createElement('li');
        const label = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.checked = selected.has(row.id);
        box.disabled = phase !== 'review' || row.status !== 'ready';
        box.onchange = () => {
          if (box.checked) selected.add(row.id);
          else selected.delete(row.id);
          sync();
        };
        label.append(box, row.title || '未命名作品');
        item.append(label);
        if (row.source && row.key) {
          const details = document.createElement('details');
          const summary = document.createElement('summary');
          summary.textContent = '来源：' + (row.source_name || row.source);
          details.append(summary);
          paragraph(details, '匹配到的作品：' + row.source + ' / ' + row.key);
          item.append(details);
        } else paragraph(item, row.source_name || '来源未注明');
        if (row.status === 'unmatched') paragraph(item, '未匹配：' + (row.reason || '没有可核对的本地作品'));
        else {
          paragraph(item, (row.favorite ? '备份中已收藏' : '备份中未收藏') + ' · ' +
            (row.groups.length ? '分组：' + row.groups.join('、') : '没有分组'));
          paragraph(item, '可定位已读 ' + row.read_count + ' 话' +
            (row.unmatched_read_count ? '，另有 ' + row.unmatched_read_count + ' 话未能按章节 URL 定位' : '') +
            ' · ' + (row.can_resume ? '可定位续读位置' : '无可导入的续读位置'));
          if (row.reason) paragraph(item, row.reason);
        }
        const outcome = outcomes.get(row.id);
        if (outcome) {
          const label = statuses[outcome.status];
          paragraph(item, (phase === 'review' ? '上次' : '') + label +
            (outcome.message && outcome.message !== label ? '：' + outcome.message : ''));
        }
        list.append(item);
      }
    }
    sync();
  }

  async function post(endpoint, body, signal) {
    const response = await fetch(endpoint, {method:'POST', body, signal});
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) throw Error(data?.error || '无法读取服务响应（HTTP ' + response.status + '）');
    return data;
  }
  function validPreview(data) {
    if (data.format !== 'Mihon' || typeof data.revision !== 'string' || !data.revision || !Array.isArray(data.rows)) return false;
    for (const row of data.rows) {
      if (!row || typeof row.id !== 'string' || !row.id) return false;
      if (row.status === 'unmatched') continue;
      if (row.status !== 'ready' || !row.version || !row.source || !row.key || !Array.isArray(row.groups) ||
          typeof row.favorite !== 'boolean' || typeof row.can_resume !== 'boolean' ||
          !Number.isSafeInteger(row.read_count) || !Number.isSafeInteger(row.unmatched_read_count)) return false;
    }
    const readyIds = data.rows.filter(row => row.status === 'ready').map(row => row.id);
    return new Set(readyIds).size === readyIds.length;
  }
  async function inspect() {
    const file = fileInput.files[0];
    if (!file || phase === 'applying') return;
    if (!/\.(tachibk|proto\.gz)$/i.test(file.name) || !file.size || file.size > 32 * 1024 * 1024) {
      phase = 'invalid';
      el('notice').textContent = '请选择非空的 .tachibk 或 .proto.gz 文件，最大 32 MiB。';
      render();
      return;
    }
    previewRequest?.abort();
    const controller = previewRequest = new AbortController();
    phase = 'loading';
    el('notice').textContent = '正在预览 ' + file.name + '…';
    render();
    try {
      const form = new FormData();
      form.append('backup', file);
      if (sourceMap.size) form.append('source_map', JSON.stringify(Object.fromEntries(sourceMap)));
      const data = await post('/api/imports/mihon/preview', form, controller.signal);
      if (controller.signal.aborted) return;
      if (!validPreview(data)) throw Error('预览版本或作品列表无效');
      const previous = new Map((preview?.rows || []).map(row => [row.id, row]));
      const next = new Map(data.rows.map(row => [row.id, row]));
      for (const id of selected) {
        const old = previous.get(id), row = next.get(id);
        if (!old || row?.status !== 'ready' || old.source !== row.source || old.key !== row.key) selected.delete(id);
      }
      preview = data;
      for (const [id, outcome] of outcomes) {
        if (outcome.status !== 'failed' || !selected.has(id)) outcomes.delete(id);
      }
      phase = 'review';
      page = 0;
      el('notice').textContent = data.rows.length ? '预览完成，请勾选作品和导入内容。' : '备份中没有作品。';
      render();
      el('review-title').focus({preventScroll:true});
    } catch (error) {
      if (controller.signal.aborted) return;
      phase = 'stale';
      el('notice').textContent = '预览失败：' + error.message;
      render();
    }
  }

  async function apply() {
    if (el('apply').disabled || phase !== 'review') return;
    const submitted = preview.rows.filter(row => row.status === 'ready' && selected.has(row.id))
      .map(({id, version}) => ({id, version}));
    const form = new FormData();
    form.append('backup', fileInput.files[0]);
    if (sourceMap.size) form.append('source_map', JSON.stringify(Object.fromEntries(sourceMap)));
    form.append('revision', preview.revision);
    form.append('selected', JSON.stringify(submitted));
    form.append('options', JSON.stringify(Object.fromEntries(types.map(input => [input.name, input.checked]))));
    phase = 'applying';
    el('notice').textContent = '正在导入所选作品…';
    render();
    try {
      const data = await post('/api/imports/mihon/apply', form);
      if (data.ok !== true || !Array.isArray(data.rows) || data.rows.length !== submitted.length ||
          data.rows.some(r => !r || !selected.has(r.id) || !Object.hasOwn(statuses, r.status)) ||
          new Set(data.rows.map(r => r.id)).size !== submitted.length) throw Error('未收到完整的逐项结果');
      const counts = {imported:0, unchanged:0, failed:0};
      for (const row of data.rows) {
        outcomes.set(row.id, row);
        counts[row.status]++;
        if (row.status !== 'failed') selected.delete(row.id);
      }
      phase = 'result';
      const firstFailure = preview.rows.findIndex(row => outcomes.get(row.id)?.status === 'failed');
      if (firstFailure >= 0) page = Math.floor(firstFailure / pageSize);
      el('notice').textContent = '已导入 ' + counts.imported + ' 部，已是最新 ' + counts.unchanged + ' 部，失败 ' +
        counts.failed + ' 部。' + (counts.failed ? '失败作品已保留勾选，可重新预览后重试。' : '');
    } catch (error) {
      phase = 'stale';
      el('notice').textContent = '导入未确认：' + error.message + '。请重新预览后核对。';
    }
    render();
    el('preview-again').focus({preventScroll:true});
  }

  function reset() {
    previewRequest?.abort();
    preview = null; page = 0; phase = 'empty';
    selected.clear(); outcomes.clear(); sourceMap.clear();
    el('notice').textContent = '';
    render();
  }
  fileInput.onchange = () => { reset(); inspect(); };
  el('clear').onclick = () => { fileInput.value = ''; reset(); fileInput.focus(); };
  el('preview-again').onclick = inspect;
  el('apply').onclick = apply;
  for (const input of types) input.onchange = sync;
  el('select-all').onclick = () => {
    for (const row of preview.rows) if (row.status === 'ready') selected.add(row.id);
    render();
  };
  el('select-none').onclick = () => { selected.clear(); render(); };
  el('prev').onclick = () => { page--; render(); };
  el('next').onclick = () => { page++; render(); };
  if (fileInput.files.length) inspect();
})();
