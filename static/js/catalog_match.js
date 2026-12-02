function mountCatalogMatch(path, refresh) {
  const open = document.getElementById('catalog-match-open');
  const dialog = document.getElementById('catalog-match');
  const get = selector => dialog.querySelector(selector);
  const form = get('form'), status = get('[data-status]'), results = get('[data-results]');
  const preview = get('[data-preview]'), apply = get('[data-apply]'), undo = get('[data-undo]');
  const cancelUndo = get('[data-cancel-undo]'), close = get('[data-close]');
  const searchView = get('[data-search-view]'), back = get('[data-back]');
  let lastCandidate;
  const labels = {title:'书名', author:'作者', description:'简介', cover:'封面'};
  let local, choice, busy = false, confirmUndo = false;
  const post = (action, fields) => requestJSON(path, {method:'POST', body:{action, ...fields}, timeout:30000});
  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }
  function action(text, fn) {
    const button = element('button', text);
    button.type = 'button'; button.onclick = fn;
    return button;
  }
  function resetPreview() {
    searchView.hidden = false; back.hidden = true; choice = null; preview.replaceChildren(); apply.hidden = true; apply.disabled = true;
  }
  function updateUndo() {
    undo.hidden = !local?.restorable;
    undo.textContent = confirmUndo ? '确认恢复' : '恢复匹配前资料';
    cancelUndo.hidden = !confirmUndo;
  }
  async function run(fn) {
    if (busy) return;
    busy = true; get('fieldset').disabled = undo.disabled = close.disabled = cancelUndo.disabled = true;
    try { await fn(); } catch (error) { status.textContent = error.message || '操作失败，请重试'; }
    finally { busy = false; get('fieldset').disabled = undo.disabled = close.disabled = cancelUndo.disabled = false; }
  }
  async function changed(data, message) {
    local = data; resetPreview(); results.replaceChildren(); confirmUndo = false; updateUndo();
    status.textContent = message;
    await refresh();
  }
  function list(data) {
    const rows = data.items;
    resetPreview(); results.replaceChildren(); confirmUndo = false; updateUndo();
    for (const row of rows) {
      const article = element('article','');
      article.append(element('strong',row.title), element('p',[row.author,row.publisher,row.date,...row.isbn,row.edition].filter(Boolean).join(' · ')),
        action('预览此版', () => run(async () => {
          lastCandidate = article.querySelector('button');
          resetPreview(); status.textContent = '正在读取此版本…';
          show(await post('preview',{candidate:row.candidate}));
        })), action('同作其他版本', () => run(async () => {
          status.textContent = '正在读取版本…'; list(await post('editions',{candidate:row.candidate}));
        })));
      results.append(article);
    }
    if (data.next) results.append(action('下一页版本', () => run(async () => {
      list(await post('editions',{page:data.next}));
    })));
    status.textContent = rows.length ? '请选择要核对的版本。' : '没有匹配结果，请核对 ISBN 或更换书名与作者。';
  }
  function show(data) {
    searchView.hidden = true; back.hidden = false; choice = data; preview.replaceChildren();
    const e = data.edition, source = element('a', e.edition + ' · Open Library');
    source.href = 'https://openlibrary.org/books/' + encodeURIComponent(e.edition);
    source.target = '_blank'; source.rel = 'noreferrer';
    preview.append(element('h3',e.title),element('p',[e.publisher,e.date,...e.isbn].filter(Boolean).join(' · ')),source);
    for (const [field, value] of Object.entries(data.fields)) {
      const row = element('article',''), label = element('label','');
      const check = document.createElement('input'); check.type = 'checkbox'; check.name = field;
      check.onchange = () => { apply.disabled = !preview.querySelector(':checked'); };
      label.append(check, ' 采用' + labels[field]); row.append(label,element('p','现有 · ' + (data.current[field] || '空')));
      if (field === 'cover') {
        const img = document.createElement('img'); img.src = data.cover; img.alt = '候选版本封面'; row.append(img);
      } else {
        const edit = document.createElement('textarea'); edit.rows = field === 'description' ? 3 : 1;
        edit.maxLength = field === 'description' ? 8000 : field === 'title' ? 256 : 300;
        edit.setAttribute('aria-label', '候选' + labels[field]); edit.value = value; row.append(edit);
      }
      preview.append(row);
    }
    apply.hidden = false; apply.disabled = true; status.textContent = data.notice || '仅应用勾选的字段。';
    dialog.scrollTop = 0; preview.focus({preventScroll:true});
  }
  back.onclick = () => { resetPreview(); status.textContent = '请选择要核对的版本。'; lastCandidate?.focus(); };
  open.onclick = () => {
    form.reset(); results.replaceChildren(); resetPreview(); local = null; confirmUndo = false; updateUndo();
    dialog.showModal(); status.textContent = '正在读取本地资料…';
    run(async () => { local = await requestJSON(path); updateUndo(); status.textContent = local.matched || ''; });
  };
  form.onsubmit = event => { event.preventDefault(); const terms = Object.fromEntries(new FormData(form)); run(async () => {
    resetPreview(); results.replaceChildren(); status.textContent = '正在搜索…';
    list(await post('search',terms));
  }); };
  apply.onclick = () => run(async () => {
    const checked = [...preview.querySelectorAll(':checked')], edits = {};
    for (const c of checked) {
      const edit = c.closest('article').querySelector('textarea');
      if (edit && edit.value !== choice.fields[c.name]) edits[c.name] = edit.value;
    }
    const data = await post('apply',{token:choice.token,fields:checked.map(c => c.name),edits});
    await changed(data,data.unchanged ? '选中字段已相同。' : '已应用选中字段。');
  });
  undo.onclick = () => {
    if (!confirmUndo) { confirmUndo = true; updateUndo(); status.textContent = '恢复上次匹配的字段，保留之后的手动编辑。'; return; }
    run(async () => {
      const data = await post('restore',{revision:local.revision});
      await changed(data,'已恢复匹配前资料。' + (data.kept?.length ? '保留后续编辑 · ' + data.kept.join('、') : ''));
    });
  };
  cancelUndo.onclick = () => { confirmUndo = false; updateUndo(); status.textContent = ''; };
  close.onclick = () => dialog.close();
  dialog.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
  dialog.addEventListener('close', () => open.focus());
}
