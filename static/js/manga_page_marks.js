// Page numbers in bookmarks are original, one-based page numbers.
function bindMangaPageMarks({endpoint, current, openPage, onClose}) {
  const panel = document.querySelector('#manga-page-marks');
  const launch = document.querySelector('#open-page-marks');
  const actions = panel.querySelector('.mark-actions');
  const list = panel.querySelector('ol');
  const status = panel.querySelector('[role=status]');
  const editor = panel.querySelector('form');
  const note = editor.querySelector('textarea');
  const fieldset = panel.querySelector('fieldset');
  let pendingWrite = Promise.resolve();
  let version = 0, shown = 40, rows = [], selection = null, editing = null;

  function button(parent, label, action) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn small';
    b.textContent = label;
    b.onclick = action;
    parent.appendChild(b);
    return b;
  }
  async function request(path, options) {
    const resp = await fetch(endpoint + path, {cache:'no-store', ...options});
    const body = await resp.json();
    if (!resp.ok || body.error) throw Error(body.error || '读取书签失败');
    return body;
  }
  function render() {
    list.replaceChildren();
    actions.replaceChildren();
    for (const page of selection?.pages || []) {
      button(actions, '收藏第 ' + page + ' 页', () => update('', 'POST',
        {chapter_id:selection.id, label:selection.label, page}, '已保存第 ' + page + ' 页'));
    }
    for (const mark of rows.slice(0, shown)) {
      const item = document.createElement('li');
      const title = document.createElement('strong');
      title.textContent = (mark.embedded ? '文件页标 · ' + mark.name + ' · ' : '') + (mark.label || mark.chapter_id) + ' · 第 ' + mark.page + ' 页';
      item.appendChild(title);
      if (mark.note) {
        const text = document.createElement('p');
        text.textContent = mark.note;
        item.appendChild(text);
      }
      const tools = document.createElement('div');
      tools.className = 'mark-actions';
      button(tools, '从这里阅读', () => {
        const problem = openPage(mark);
        if (problem) status.textContent = problem;
        else panel.close();
      });
      item.appendChild(tools);
      list.appendChild(item);
      if (mark.embedded) continue;
      button(tools, '备注', () => {
        editing = mark.id;
        note.value = mark.note;
        editor.hidden = false;
        note.focus();
      });
      button(tools, '移除', () => {
        if (confirm('移除“' + title.textContent + '”的书签？')) {
          update('/' + mark.id, 'DELETE', undefined, '书签已移除');
        }
      });
    }
    panel.querySelector('.mark-more').hidden = shown >= rows.length;
  }

  async function refresh(message) {
    const seq = ++version;
    fieldset.disabled = true;
    try {
      await pendingWrite;
      if (seq !== version || !panel.open) return;
      const result = await request('');
      if (seq !== version || !panel.open) return;
      const embedded = result.embedded || [];
      rows = [...result.items, ...embedded.map(mark => ({...mark, embedded:true}))];
      status.textContent = message || (rows.length
        ? [result.items.length + ' 枚个人书签', embedded.length && embedded.length + ' 个文件页标'].filter(Boolean).join(' · ')
        : '这部漫画还没有页书签');
      if (result.embedded_error) status.textContent += ' · ' + result.embedded_error;
      render();
    } catch (error) {
      if (seq === version && panel.open) status.textContent = error.message;
    } finally {
      if (seq === version && panel.open) fieldset.disabled = false;
    }
  }
  async function update(path, method, value, message) {
    const seq = ++version;
    fieldset.disabled = true;
    const write = request(path, {method, headers:{'Content-Type':'application/json'}, body:JSON.stringify(value)});
    pendingWrite = write.catch(() => {});
    try {
      await write;
      if (seq !== version || !panel.open) return;
      editor.hidden = true;
      await refresh(message);
    } catch (error) {
      if (seq === version && panel.open) status.textContent = error.message;
    } finally {
      if (seq === version && panel.open) fieldset.disabled = false;
    }
  }
  launch.onclick = () => {
    ++version;
    selection = current();
    editing = null;
    shown = 40;
    rows = [];
    editor.hidden = true;
    panel.querySelector('fieldset').disabled = false;
    render();
    status.textContent = '正在读取书签…';
    panel.showModal();
    refresh();
  };
  panel.querySelector('.mark-close').onclick = () => panel.close();
  panel.querySelector('.mark-retry').onclick = () => refresh();
  panel.querySelector('.mark-more').onclick = () => { shown += 40; render(); };
  panel.querySelector('.mark-cancel').onclick = () => { editor.hidden = true; };
  editor.onsubmit = e => { e.preventDefault(); update('/' + editing, 'POST', {note:note.value}, '备注已保存'); };
  panel.addEventListener('close', () => { ++version; onClose(); });
}
