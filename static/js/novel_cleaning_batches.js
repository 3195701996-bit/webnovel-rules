function mountCleaningBatches(key, request, reload) {
  const dialog = document.getElementById('clean-batches');
  const title = dialog.querySelector('h2');
  const content = dialog.querySelector('[data-content]');
  const actions = dialog.querySelector('[data-actions]');
  const status = dialog.querySelector('[role=status]');
  const path = '/api/books/' + encodeURIComponent(key) + '/reclean/batches';
  const labels = {ready:'可恢复', already_before:'已在清洗前版本', conflict:'版本冲突',
    failed:'处理失败', not_applied:'该章未完成清洗'};
  let batch, opener, onChange, changed, writing, seq = 0;
  let previous;
  const chosen = new Set();

  function element(parent, tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    parent.append(node);
    return node;
  }
  function button(parent, text, click) {
    const node = element(parent, 'button', text);
    node.type = 'button'; node.onclick = click;
    return node;
  }
  function screen(label, goBack) {
    ++seq;
    previous = goBack;
    title.textContent = label;
    content.replaceChildren();
    actions.replaceChildren();
    status.textContent = '';
    if (goBack) button(actions, goBack === list ? '返回批次列表' : '返回章节', goBack);
    button(actions, '关闭', () => dialog.close());
    title.focus({preventScroll:true});
    content.scrollTop = 0;
  }
  async function read(url, render, retry) {
    const token = ++seq;
    status.textContent = '正在核对…';
    try {
      const data = await request(url, {timeout:120000});
      if (token === seq && dialog.open) render(data);
    } catch (error) {
      if (token !== seq || !dialog.open) return;
      status.textContent = '读取失败：' + error.message;
      button(actions, '重试读取', retry);
    }
  }
  function list() {
    batch = null;
    screen('清洗批次');
    read(path, data => {
      if (!data.ok || !Array.isArray(data.items)) throw Error('批次列表无效');
      if (!data.items.length) {
        element(content, 'p', '尚无批次检查点。早期的逐章存档可在“恢复清洗前原文”查看。');
      }
      data.items.forEach(row => {
        const label = new Date(row.created_at).toLocaleString() + ' · ' + row.chapter_count + ' 章 · ' + row.id.slice(0, 8);
        button(content, label, () => openBatch(row.id)).className = 'batch-item';
      });
    }, list);
  }
  function openBatch(id, preserve = false) {
    screen('核对清洗批次', list);
    read(path + '/' + encodeURIComponent(id), data => {
      if (!data.ok || data.id !== id || !Array.isArray(data.items)) throw Error('批次版本无效');
      batch = data;
      if (!preserve) {
        chosen.clear();
        data.items.filter(row => row.status === 'ready').forEach(row => chosen.add(row.id));
      }
      details();
    }, () => openBatch(id, preserve));
  }
  function details(focusRow) {
    screen('核对清洗批次', list);
    element(content, 'p', new Date(batch.created_at).toLocaleString() + ' · ' + batch.id.slice(0, 8) +
      ' · ' + batch.items.length + ' 章。恢复时会再次核对每章当前版本。');
    if (batch.export_pending) element(content, 'p', batch.export_error || '全文 TXT 待重建。');
    const checks = [];
    const eligible = row => row.status === 'ready' || (row.status === 'failed' && chosen.has(row.id));
    const restore = button(actions, '', () => apply({ids:batch.items.filter(r => eligible(r) && chosen.has(r.id)).map(r => r.id)}));
    function sync() {
      const count = checks.filter(input => input.checked && !input.disabled).length;
      restore.textContent = '确认恢复（' + count + ' 章）';
      restore.disabled = !count;
    }
    for (const row of batch.items) {
      const section = element(content, 'section');
      const label = element(section, 'label');
      const checkbox = element(label, 'input');
      checkbox.type = 'checkbox'; checkbox.disabled = !eligible(row);
      checkbox.checked = chosen.has(row.id) && !checkbox.disabled;
      checkbox.onchange = () => {
        if (checkbox.checked) chosen.add(row.id);
        else chosen.delete(row.id);
        sync();
      };
      checks.push(checkbox);
      element(label, 'span', '第 ' + row.index + ' 章 · ' + row.name);
      element(section, 'p', (labels[row.status] || '无法核对') + (row.error ? ' · ' + row.error : ''));
      const compare = button(section, '核对版本与差异', () => differences(row, 0));
      if (row.id === focusRow) compare.focus();
    }
    button(actions, '重新核对', () => openBatch(batch.id, true));
    if (batch.export_pending) button(actions, '仅重建全文 TXT', () => apply({rebuild_only:true}));
    sync();
  }
  function differences(row, page) {
    screen('批次版本与差异', () => details(row.id));
    element(content, 'h3', '第 ' + row.index + ' 章 · ' + row.name);
    const metadata = element(content, 'details');
    element(metadata, 'summary', '核对三个版本的 SHA-256');
    const versions = element(metadata, 'dl');
    const afterLabel = row.write_state === 'unconfirmed' || row.write_state === 'not_applied' ||
      row.status === 'not_applied' ? '计划清洗后' : '清洗后';
    for (const [label, digest] of [['清洗前', row.before_sha256], [afterLabel, row.after_sha256], ['核对时的正文', row.current_sha256]]) {
      element(versions, 'dt', label + ' SHA-256');
      element(versions, 'dd', digest || '无法读取');
    }
    const url = path + '/' + encodeURIComponent(batch.id) + '/diff/' + encodeURIComponent(row.id) + '?page=' + page;
    read(url, data => {
      if (!data.change) { status.textContent = '没有正文差异'; return; }
      const c = data.change;
      element(content, 'p', '从原文第 ' + c.line + ' 行起');
      for (const [label, side] of [['清洗前', 'before'], [afterLabel, 'after']]) {
        element(content, 'strong', label);
        const line = element(content, 'pre');
        const value = [...c[side]];
        const [start, end] = c[side + '_range'];
        line.append(value.slice(0, start).join(''));
        element(line, 'mark', value.slice(start, end).join(''));
        line.append(value.slice(end).join('') || (!value.length ? '（空）' : ''));
      }
      if (page) button(actions, '上一处差异', () => differences(row, page - 1));
      if (page + 1 < data.total) button(actions, '下一处差异', () => differences(row, page + 1));
      status.textContent = '差异 ' + (page + 1) + ' / ' + data.total;
    }, () => differences(row, page));
  }
  async function apply(body) {
    if (writing) return;
    const id = batch.id;
    writing = true; changed = true; ++seq;
    actions.inert = content.inert = true;
    status.textContent = body.rebuild_only ? '正在重建全文…' : '正在逐章核对并恢复…';
    try {
      const result = await request(path + '/' + encodeURIComponent(id) + '/restore', {method:'POST', body, timeout:120000});
      if (!result.ok || result.id !== id || !Array.isArray(result.items)) throw Error('批次恢复结果无效');
      batch = result;
      details();
      const conflicts = batch.items.filter(r => r.status === 'conflict').length;
      const failed = batch.items.filter(r => r.status === 'failed').length;
      status.textContent = '本次恢复 ' + result.restored + ' 章。' +
        (conflicts ? conflicts + ' 章版本冲突。' : '') + (failed ? failed + ' 章处理失败。' : '') +
        (result.export_error || (result.txt_rebuilt ? '全文 TXT 已重建。' : ''));
    } catch (error) {
      status.textContent = '未收到完整结果：' + error.message + '。可重新核对或重试。';
    } finally {
      writing = false;
      actions.inert = content.inert = false;
    }
  }
  dialog.addEventListener('cancel', event => {
    if (writing || previous) event.preventDefault();
    if (!writing && previous) { ++seq; previous(); }
  });
  dialog.addEventListener('close', () => {
    ++seq;
    // The native dialog normally restores focus before this queued event; respect subsequent keyboard navigation.
    if (document.activeElement === document.body) opener?.focus({preventScroll:true});
    if (changed) { reload().catch(() => {}); onChange?.(); }
  });
  return (id, callback) => {
    if (dialog.open) return;
    opener = document.activeElement;
    onChange = callback;
    changed = false;
    dialog.showModal();
    if (id) openBatch(id);
    else list();
  };
}
