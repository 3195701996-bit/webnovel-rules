function mountRepeatedFooters(path, request, openBatches, onChange) {
  const dialog = document.getElementById('repeated-footers');
  const heading = dialog.querySelector('h2');
  const summary = dialog.querySelector('[data-summary]');
  const pages = dialog.querySelector('[data-pages]');
  const content = dialog.querySelector('[data-content]');
  const status = dialog.querySelector('[role=status]');
  const actions = dialog.querySelector('[data-actions]');
  let revision, group, listPage, opener, sequence = 0, writing = false, changed;
  let all = false;
  // With an explicit group-wide selection these IDs are kept. Otherwise only these IDs are removed.
  const exceptions = new Set();

  function node(parent, tag, text) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    parent.append(el);
    return el;
  }
  function button(parent, label, click) {
    const el = node(parent, 'button', label);
    el.type = 'button'; el.onclick = click;
    return el;
  }
  function screen(title) {
    heading.textContent = title;
    for (const el of [summary, pages, content, status, actions]) el.replaceChildren();
    content.scrollTop = 0;
    heading.focus({preventScroll:true});
  }
  function closeButton() {
    button(actions, '关闭', () => dialog.close());
  }
  function rescan() {
    revision = null;
    return groups(1);
  }
  function failed(error, uncertain = false) {
    group = null;
    exceptions.clear();
    screen('重新核对重复页脚');
    status.textContent = error.status === 409 ? '正文已变更，旧选择已清空。' :
      (uncertain ? '未收到完整结果，请核对清洗批次。' : '读取失败。') + error.message;
    button(actions, '重新扫描', rescan).focus();
    if (uncertain && openBatches) button(actions, '查看清洗批次', () => openBatches(null, rescan));
    closeButton();
  }
  function pagination(data, go, hits = false) {
    node(pages, 'span', '第 ' + data.page + ' / ' + data.pages + ' 页');
    const controls = [
      [hits ? '首处' : '首页', 1, 'first'], ['上页', data.page - 1],
      ['下页', data.page + 1], [hits ? '末处' : '末页', data.pages, 'last']
    ];
    for (const [label, page, anchor] of controls) {
      button(pages, label, () => go(page, anchor)).disabled =
        page < 1 || page > data.pages || (!hits && page === data.page);
    }
  }
  function checkPage(data, page) {
    if (!data.ok || !data.revision || data.page !== page || !Array.isArray(data.items) ||
        !Number.isInteger(data.total) || !Number.isInteger(data.pages)) throw Error('分页结果无效');
    if (revision && data.revision !== revision) throw Object.assign(Error('正文已变更'), {status:409});
  }
  async function groups(page, focusId) {
    const token = ++sequence;
    group = null; all = false; exceptions.clear();
    screen('查找重复页脚'); closeButton();
    status.textContent = '正在扫描已下载正文…';
    try {
      const data = await request(path + '?page=' + page, {timeout:120000});
      if (sequence !== token) return;
      checkPage(data, page);
      revision = data.revision; listPage = page;
      actions.replaceChildren();
      button(actions, '重新扫描', rescan);
      closeButton();
      summary.textContent = '已扫描 ' + data.scanned + ' 章 · ' + data.total + ' 条候选';
      status.textContent = data.total ? '选择一条候选，核对命中位置。' : '没有找到重复页脚。';
      if (data.pages > 1) pagination(data, p => groups(p));
      for (const row of data.items) {
        const choose = button(content, '', () => { group = row; hits(1); });
        choose.className = 'candidate';
        node(choose, 'strong', row.text);
        node(choose, 'span', row.chapters + ' 章 · ' + row.hits + ' 处');
        if (row.id === focusId) choose.focus();
      }
    } catch (error) { if (sequence === token) failed(error); }
  }
  async function hitPage(page) {
    const url = path + '/' + encodeURIComponent(group.id) + '?' + new URLSearchParams({revision, page});
    const data = await request(url, {timeout:120000});
    checkPage(data, page);
    if (data.group?.id !== group?.id || data.total !== group.hits || !data.pages ||
        !data.items.length || data.items.some(hit => !hit.id)) throw Error('命中范围已变化');
    return data;
  }
  async function hits(page, anchor) {
    const token = ++sequence;
    screen('核对重复页脚'); closeButton();
    status.textContent = '正在读取命中前后文…';
    try {
      const data = await hitPage(page);
      if (sequence !== token) return;
      actions.replaceChildren();
      summary.textContent = group.text;
      pagination(data, hits, true);
      button(actions, '返回候选', () => groups(listPage, group.id));
      const bulk = button(actions, '', () => {
        all = selectedCount() !== group.hits;
        exceptions.clear();
        sync();
      });
      const confirm = button(actions, '', () => apply(data));
      confirm.dataset.apply = '';
      closeButton();
      const checks = [];
      function sync() {
        const count = selectedCount();
        for (const [id, check] of checks) check.checked = all !== exceptions.has(id);
        bulk.textContent = count === data.total ? '全部保留' : '选中本组全部';
        confirm.textContent = '确认清洗（' + count + ' 处）';
        confirm.disabled = !count;
        status.textContent = '本组 ' + data.total + ' 处 · 清洗 ' + count + ' 处 · 保留 ' + (data.total - count) + ' 处';
      }
      for (const hit of data.items) {
        const row = node(content, 'section'); row.className = 'hit';
        const location = '目录第 ' + hit.index + ' 项 · ' + hit.name + ' · ' + hit.position;
        node(row, 'h3', location);
        const context = node(row, 'div'); context.className = 'context';
        context.id = 'repeated-context-' + hit.id;
        if (hit.before) node(context, 'div', hit.before);
        node(context, 'mark', hit.text);
        if (hit.after) node(context, 'div', hit.after);
        const label = node(row, 'label');
        const check = node(label, 'input'); check.type = 'checkbox';
        label.append('清洗此处');
        check.setAttribute('aria-label', '清洗此处 · ' + location);
        check.setAttribute('aria-describedby', context.id);
        check.onchange = () => {
          if (check.checked !== all) exceptions.add(hit.id); else exceptions.delete(hit.id);
          sync();
        };
        checks.push([hit.id, check]);
      }
      sync();
      if (anchor) {
        const row = anchor === 'last' ? content.lastElementChild : content.firstElementChild;
        row.querySelector('input').focus({preventScroll:true});
        row.scrollIntoView({block:anchor === 'last' ? 'end' : 'start'});
      }
    } catch (error) { if (sequence === token) failed(error); }
  }
  function selectedCount() { return all ? group.hits - exceptions.size : exceptions.size; }

  // The API accepts exclusions. For individual picks, retain every unvisited hit, including later pages.
  async function exclusions(current) {
    if (all) return [...exceptions];
    const ids = new Set();
    for (let p = 1; p <= current.pages; p++) {
      const data = p === current.page ? current : await hitPage(p);
      for (const hit of data.items) ids.add(hit.id);
    }
    if (ids.size !== current.total || [...exceptions].some(id => !ids.has(id))) {
      throw Error('无法核对全部命中，请重新扫描');
    }
    return [...ids].filter(id => !exceptions.has(id));
  }
  async function apply(current) {
    if (writing || !selectedCount()) return;
    writing = true;
    for (const el of [content, pages, actions]) el.inert = true;
    status.textContent = '正在核对并清洗选中位置…';
    let sent = false;
    try {
      const exclude = await exclusions(current);
      sent = true; changed = true;
      const data = await request(path, {method:'POST', body:{revision, group:group.id, exclude}, timeout:120000});
      if (!data.ok || !Array.isArray(data.failed)) throw Error(data.error || '清洗结果无效');
      group = null;
      screen('重复页脚清洗结果');
      summary.textContent = '已清洗 ' + data.changed + ' 章，移除 ' + data.removed + ' 处。';
      status.textContent = (data.txt_rebuilt ? '全文 TXT 已重建。' : '全文 TXT 未重建。') +
        (data.failed.length ? '有 ' + data.failed.length + ' 项失败。' : '');
      for (const row of data.failed) {
        const where = row.index > 0 ? '目录第 ' + row.index + ' 项' : '全文导出';
        node(content, 'p', where + ' · ' + row.reason);
      }
      if (data.batch_id && openBatches) {
        button(actions, '查看本次清洗批次', () => openBatches(data.batch_id, rescan));
      }
      button(actions, '重新扫描', rescan);
      closeButton();
    } catch (error) { failed(error, sent && error.status !== 409); }
    finally {
      writing = false;
      for (const el of [content, pages, actions]) el.inert = false;
      heading.focus();
    }
  }
  dialog.addEventListener('cancel', event => {
    if (writing || group) event.preventDefault();
    if (!writing && group) groups(listPage, group.id);
  });
  dialog.addEventListener('close', () => {
    ++sequence;
    if (document.activeElement === document.body) opener?.focus({preventScroll:true});
    if (changed) onChange();
  });
  return () => {
    if (dialog.open) return;
    changed = false; opener = document.activeElement;
    dialog.showModal();
    rescan();
  };
}
