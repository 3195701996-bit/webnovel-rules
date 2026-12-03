(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const key = el('shell-main').dataset.bookKey;
  const api = '/api/books/' + encodeURIComponent(key) + '/annotations';
  const pageSize = 30;
  const selected = new Map();
  let list = [], scope = [], page = 1, ready = false, request = 0, loading = false;
  let fileUrl = '', card = null, cardIndex = 0;
  const parent = document.querySelector('[data-reader-parent]');
  readerChildParent.set(parent.href, parent.textContent, url => {
    if (url.pathname === '/novel_detail' && url.searchParams.get('key') === key) return '返回作品';
    if (url.pathname === '/reader/' + encodeURIComponent(key)) return '返回阅读器';
    return '';
  });

  const exchange = readestExchange(api, () => Array.from(selected, ([id, revision]) => ({id, revision})),
    () => el('include-notes').checked, read);
  function clearFile() {
    el('save-file').removeAttribute('href');
    el('image').removeAttribute('src');
    if (fileUrl) URL.revokeObjectURL(fileUrl);
    fileUrl = '';
  }
  function invalidate() {
    ++request;
    exchange.cancelExport();
    loading = false;
    clearFile(); card = null;
    el('markdown').textContent = '';
    el('preview').hidden = true;
    el('status').textContent = '';
  }
  function controls() {
    const n = selected.size;
    el('readest-save').disabled = !ready || !n;
    el('count').textContent = '已选 ' + n + ' 条';
    el('jump-export').hidden = !n || scope.length < 7;
    el('jump-export').textContent = '导出已选摘录（' + n + '）';
    el('prepare-md').disabled = !ready || loading || n === 0;
    el('prepare-png').disabled = !ready || loading || n !== 1;
    el('card-hint').hidden = n === 1;
    el('chapter').disabled = !ready || !list.length;
    el('include-notes').disabled = !ready;
    const local = !!el('chapter').value;
    el('select-scope').textContent = local ? '全选本章' : '全选本书';
    el('clear-scope').textContent = local ? '清除本章选择' : '清除本书选择';
    el('select-scope').disabled = !ready || scope.every(row => selected.has(row.id));
    el('clear-scope').disabled = !ready || !scope.some(row => selected.has(row.id));
  }
  function render() {
    const subset = el('chapter').value;
    scope = subset ? list.filter(row => row.url === subset) : list;
    const pages = Math.max(1, Math.ceil(scope.length / pageSize));
    page = Math.min(page, pages);
    el('page').textContent = page + ' / ' + pages;
    el('pagination').hidden = pages === 1;
    el('prev').disabled = page === 1; el('next').disabled = page === pages;
    const rows = scope.slice((page - 1) * pageSize, page * pageSize).map(row => {
      const label = document.createElement('label'), input = document.createElement('input');
      const text = document.createElement('span'), chapter = document.createElement('small');
      label.className = 'export-mark'; input.type = 'checkbox'; input.checked = selected.has(row.id);
      input.disabled = !ready;
      input.onchange = () => {
        invalidate();
        if (input.checked) selected.set(row.id, row.revision);
        else selected.delete(row.id);
        controls();
      };
      const chars = Array.from(row.quote);
      text.append(chars.length > 100 ? chars.slice(0, 100).join('') + '…' : row.quote);
      chapter.textContent = row.title;
      text.append(chapter); label.append(input, text); return label;
    });
    el('marks').replaceChildren(...rows);
    controls();
  }
  async function read() {
    invalidate();
    const ticket = request;
    ready = false; el('reload').hidden = true;
    render(); el('status').textContent = '正在读取笔记…';
    try {
      const data = await window.requestJSON(api);
      if (request !== ticket) return;
      if (!data.ok || !Array.isArray(data.items)) throw Error('笔记列表无效');
      el('readest-exchange').hidden = !data.epub_exchange;
      list = data.items;
      const revisions = new Map(list.map(row => [row.id, row.revision]));
      const oldCount = selected.size;
      for (const [id, revision] of selected) if (revisions.get(id) !== revision) selected.delete(id);
      const previousChapter = el('chapter').value;
      const chapters = new Map(list.map(row => [row.url, row.title]));
      el('chapter').replaceChildren(new Option('全书', ''), ...Array.from(chapters, ([url, name]) => new Option(name, url)));
      if (chapters.has(previousChapter)) el('chapter').value = previousChapter;
      ready = true;
      el('status').textContent = selected.size !== oldCount ? '已更新笔记。请重新勾选有改动的摘录。' :
        list.length ? '' : '本书尚无划线笔记，可在阅读时选中文字并保存。';
    } catch (e) {
      if (ticket !== request) return;
      el('status').textContent = '读取笔记失败。' + e.message;
      el('reload').hidden = false;
    }
    render();
  }
  function file(blob, name) {
    clearFile(); fileUrl = URL.createObjectURL(blob);
    el('save-file').href = fileUrl; el('save-file').download = name;
  }
  async function draw(index, ticket) {
    const current = card;
    if (!current) return;
    cardIndex = index;
    el('prev-card').disabled = index === 0;
    el('next-card').disabled = index >= current.pages.length - 1;
    el('save-file').removeAttribute('href');
    const bitmap = await annotationCard.png(current.pages, index, current.color);
    if (request !== ticket) return;
    file(bitmap, current.name + '-' + (index + 1) + '.png');
    el('image').src = fileUrl;
    el('image').alt = '摘录图卡，第 ' + (index + 1) + ' 张，共 ' + current.pages.length + ' 张';
    el('card-pages').hidden = current.pages.length === 1;
    el('card-counter').textContent = (index + 1) + ' / ' + current.pages.length;
    el('save-file').textContent = current.pages.length === 1 ? '保存 PNG 图卡' : '保存第 ' + (index + 1) + ' 张 PNG';
  }
  async function prepare(png) {
    invalidate();
    const ticket = request;
    loading = true; controls(); el('status').textContent = '正在核对所选笔记…';
    try {
      const data = await window.requestJSON(api + '/export', {method:'POST', body:{
        items:Array.from(selected, ([id, revision]) => ({id, revision})), include_notes:el('include-notes').checked
      }});
      if (request !== ticket) return;
      if (!data.ok || typeof data.markdown !== 'string' || typeof data.filename !== 'string' ||
          !Array.isArray(data.items) || data.items.length !== selected.size ||
          data.items.some(item => !selected.has(item.id))) throw Error('导出内容不完整');
      el('markdown').hidden = png; el('image').hidden = !png; el('card-pages').hidden = true;
      if (png) {
        const item = data.items[0];
        card = {pages:annotationCard.layout(data.title, item), color:item.color, name:data.filename.replace(/\.md$/i, '')};
        await draw(0, ticket);
        if (request !== ticket) return;
      } else {
        el('markdown').textContent = data.markdown;
        file(new Blob([data.markdown], {type:'text/markdown;charset=utf-8'}), data.filename);
        el('save-file').textContent = '保存 Markdown';
      }
      el('preview-heading').textContent = png ? '图卡预览' : 'Markdown 预览';
      el('status').textContent = ''; el('preview').hidden = false;
      el('preview-heading').focus();
    } catch (e) {
      if (request !== ticket) return;
      invalidate();
      if (e.status === 409 || e.status === 404) { ready = false; el('reload').hidden = false; render(); }
      el('status').textContent = '生成失败。' + e.message;
    } finally {
      if (request === ticket) loading = false;
      controls();
    }
  }
  async function turnCard(index) {
    const ticket = ++request;
    try { await draw(index, ticket); }
    catch (e) { if (ticket === request) { invalidate(); controls(); el('status').textContent = e.message; } }
  }
  el('select-scope').onclick = () => { invalidate(); for (const item of scope) selected.set(item.id, item.revision); render(); };
  el('clear-scope').onclick = () => { invalidate(); for (const item of scope) selected.delete(item.id); render(); };
  el('chapter').onchange = () => { page = 1; render(); };
  el('include-notes').onchange = () => { invalidate(); controls(); };
  el('prev').onclick = () => { --page; render(); }; el('next').onclick = () => { ++page; render(); };
  el('prepare-md').onclick = () => prepare(false); el('prepare-png').onclick = () => prepare(true);
  el('prev-card').onclick = () => turnCard(cardIndex - 1);
  el('next-card').onclick = () => turnCard(cardIndex + 1);
  el('reload').onclick = read;
  window.addEventListener('pagehide', invalidate);
  window.addEventListener('pageshow', event => { if (event.persisted) read(); });
  read();
})();
