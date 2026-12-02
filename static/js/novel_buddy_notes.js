(() => {
  const el = id => document.getElementById(id);
  const key = el('shell-main').dataset.key;
  const params = new URLSearchParams(location.search);
  const chapterUrl = params.get('chapter_url');
  const path = '/api/books/' + encodeURIComponent(key) + '/buddy-notes';
  const back = document.querySelector('[data-reader-parent]');
  const reader = '/reader/' + encodeURIComponent(key);
  readerChildParent.set(back.href, back.textContent, url => {
    if (url.pathname === '/novel_detail' && url.searchParams.get('key') === key) return '返回作品';
    if (url.pathname === reader && !url.searchParams.has('private') &&
        (!url.searchParams.has('ch') || (url.searchParams.get('ch') === params.get('ch') &&
        (!url.searchParams.has('chapter_url') || url.searchParams.get('chapter_url') === chapterUrl)))) return '返回阅读器';
    return '';
  });

  const workspace = el('workspace');
  let edition, positions = [], page = 1, previewFile = null;
  function node(tag, text) {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  }
  function selection() {
    return [...el('items').querySelectorAll('input:checked')].map(box => box.value);
  }
  function updateExport() {
    const count = selection().length;
    el('export').disabled = !count;
    el('export').textContent = count ? '导出所选留言（' + count + '）' : '导出所选留言';
    for (const box of el('items').querySelectorAll('input')) box.disabled = !box.checked && count >= 128;
  }
  function updateDraft() {
    el('save').disabled = !el('position').value || !el('note').value.trim();
    const chosen = positions[el('position').value];
    el('selected-position').hidden = !chosen;
    el('selected-position').textContent = chosen ? chosen.label : '';
  }
  function resetFile() {
    previewFile = null;
    el('file').value = '';
    el('preview').hidden = true;
    el('preview-counts').textContent = '';
  }

  async function checkedJSON(url, options) {
    const data = await requestJSON(url, options);
    if (!data.ok) throw Error(data.error || '无法读取本机书库。');
    return data;
  }
  async function operate(status, action) {
    if (workspace.disabled) return;
    workspace.disabled = true;
    status.textContent = '';
    try { await action(); }
    catch (error) { status.textContent = error.message; }
    finally { workspace.disabled = false; }
  }

  function renderItems(items, selected) {
    const rows = document.createDocumentFragment();
    for (const item of items) {
      const row = document.createElement('li');
      const byline = node('p', (item.own ? '我' : '朋友') + ' · ' + item.chapter + ' · 第 ' + (item.paragraph + 1) + ' 段');
      byline.className = 'byline';
      const body = node('p', item.text);
      body.className = 'body-text';
      const actions = document.createElement('div');
      actions.className = 'actions';
      if (item.own) {
        const label = document.createElement('label'), box = document.createElement('input');
        box.type = 'checkbox';
        box.value = item.id;
        box.checked = selected.includes(item.id);
        label.append(box, '选入导出文件');
        actions.append(label);
      }
      const remove = node('button', '移除');
      remove.type = 'button';
      remove.className = 'btn small';
      remove.onclick = () => {
        if (!window.confirm('从本机移除这条留言？')) return;
        operate(el('list-status'), async () => {
          await checkedJSON(path + '/' + encodeURIComponent(item.id) + '?' + new URLSearchParams({edition}), {method:'DELETE'});
          el('list-status').textContent = '已移除这条留言。';
          await load();
        });
      };
      actions.append(remove);
      row.append(byline, body, actions);
      rows.append(row);
    }
    el('items').replaceChildren(rows);
    updateExport();
  }

  async function load(wanted = page) {
    el('retry').hidden = true;
    try {
      const query = new URLSearchParams({position_page:wanted});
      if (chapterUrl) query.set('chapter_url', chapterUrl);
      const data = await checkedJSON(path + '?' + query, {cache:'no-store'});
      const sameEdition = edition === data.edition;
      const previous = sameEdition && positions[el('position').value];
      if (!sameEdition) {
        el('note').value = '';
        resetFile();
        el('file-status').textContent = '';
      }
      edition = data.edition;
      positions = data.positions;
      page = data.position_page || wanted;
      el('position-pages').hidden = page === 1 && !data.more_positions;
      el('prev').disabled = page === 1;
      el('next').disabled = !data.more_positions;
      el('page-number').textContent = '第 ' + page + ' 页';
      el('book-title').textContent = data.title;
      document.title = data.title + ' · 离线共读留言';
      const choices = el('position');
      choices.replaceChildren(new Option(positions.length ? '请选择已读片段' : '暂无已读片段', ''));
      positions.forEach((pos, i) => {
        const option = new Option(pos.chapter + ' · 第 ' + (pos.paragraph + 1) + ' 段 · ' + pos.label, String(i));
        choices.add(option);
        if (previous && ['chapter_url','revision','paragraph','start','end'].every(k => previous[k] === pos[k])) option.selected = true;
      });
      choices.disabled = el('note').disabled = !positions.length;
      updateDraft();
      el('position-help').textContent = !positions.length ? '请在阅读器中读过正文，再从该章打开共读留言。' :
        chapterUrl ? '可选位置来自本章的阅读记录。' : '可选位置来自近期读过的章节。';
      el('counts').textContent = '可见 ' + data.items.length + ' 条 · 未解锁 ' + data.locked + ' 条';
      const hasOwn = data.items.some(item => item.own);
      el('export-help').hidden = el('export').hidden = !hasOwn;
      renderItems(data.items, sameEdition ? selection() : []);
      workspace.hidden = false;
      el('load-status').textContent = '';
    } catch (error) {
      workspace.hidden = true;
      el('items').replaceChildren();
      resetFile();
      el('load-status').textContent = error.message;
      el('retry').hidden = false;
    }
  }

  el('retry').onclick = () => load();
  el('prev').onclick = () => operate(el('write-status'), () => load(page - 1));
  el('next').onclick = () => operate(el('write-status'), () => load(page + 1));
  el('items').onchange = updateExport;
  el('note').oninput = el('position').onchange = updateDraft;
  el('write-form').onsubmit = event => {
    event.preventDefault();
    if (el('save').disabled) return;
    const {chapter_url, revision, paragraph, start, end} = positions[el('position').value];
    operate(el('write-status'), async () => {
      await checkedJSON(path, {method:'POST', body:{edition, position:{chapter_url, revision, paragraph, start, end}, text:el('note').value.trim()}});
      el('note').value = '';
      el('write-status').textContent = '已保存到本机。';
      await load();
    });
  };

  // Keep the file opaque. Both calls send the same selected bytes, and only
  // the server's count summary can appear in the preview.
  async function transfer(suffix, body) {
    const response = await fetch(path + suffix, {
      method:'POST', headers:{'Content-Type':'application/json'}, body, signal:AbortSignal.timeout(30000)
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw Error(error.error || '文件操作失败（HTTP ' + response.status + '）。');
    }
    return response;
  }
  async function fileSummary(action, file) {
    const data = await (await transfer(action, file)).json();
    if (!data.ok) throw Error(data.error || '无法处理这个留言文件。');
    return data;
  }
  function counts(data) {
    return '新增 ' + data.new + ' 条，已有 ' + data.existing + ' 条，可见 ' + data.visible + ' 条，未解锁 ' + data.locked + ' 条。';
  }
  el('file').onchange = () => {
    const file = el('file').files[0];
    previewFile = null;
    el('preview').hidden = true;
    el('preview-counts').textContent = '';
    operate(el('file-status'), async () => {
      if (!file) return;
      let data;
      try {
        if (file.size > 512 * 1024) throw Error('文件超过 512 KiB，请重新选择。');
        data = await fileSummary('/preview', file);
      } catch (error) {
        resetFile();
        throw error;
      }
      previewFile = file;
      el('file-status').textContent = '待导入《' + data.title + '》';
      el('preview-counts').textContent = counts(data);
      el('preview').hidden = false;
    });
  };
  el('cancel').onclick = () => {
    resetFile();
    el('file-status').textContent = '已取消导入。';
    el('file').focus();
  };
  el('confirm').onclick = () => {
    if (!previewFile || previewFile !== el('file').files[0]) return;
    operate(el('file-status'), async () => {
      const data = await fileSummary('/import', previewFile);
      resetFile();
      el('file-status').textContent = '已导入。' + counts(data);
      await load();
    });
  };
  el('export').onclick = () => {
    const ids = selection();
    if (!ids.length) return;
    operate(el('list-status'), async () => {
      const response = await transfer('/export', JSON.stringify({edition, ids}));
      if (!response.headers.get('Content-Type')?.includes('application/json') ||
          !response.headers.get('Content-Disposition')?.toLowerCase().startsWith('attachment')) throw Error('未收到 JSON 附件，请重试。');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.download = '共读留言.json';
      link.href = url;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      el('list-status').textContent = '已交给浏览器下载，共 ' + ids.length + ' 条。';
    });
  };
  addEventListener('pagehide', () => { workspace.hidden = true; });
  addEventListener('pageshow', event => { if (event.persisted) load(); });
  load();
})();
