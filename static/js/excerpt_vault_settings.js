(() => {
  const el = id => document.getElementById(id), vaults = window.excerptVault;
  let vault, jobs = [], marks = [], page = 0, loadNumber = 0;
  const size = 25, books = new Map();
  function message(text) { el('message').textContent = text; }
  function checkbox(text, selected) {
    const label = document.createElement('label'), box = document.createElement('input');
    box.type = 'checkbox'; box.checked = selected; box.disabled = !vault;
    label.append(box, document.createTextNode(text));
    return {label, box};
  }
  function paintMarks() {
    const key = el('edition').value, first = page * size;
    const selected = new Set(jobs.filter(j => j.book === key && j.selected).map(j => j.annotation));
    el('marks').replaceChildren();
    for (const mark of marks.slice(first, first + size)) {
      const row = document.createElement('li');
      const {box, label} = checkbox(mark.title + ' · ' + mark.quote, selected.has(mark.id));
      box.onchange = async () => {
        box.disabled = true;
        try { await vaults.select(vault.id, key, mark, box.checked); await records(); }
        catch (e) { box.checked = !box.checked; message(e.message); }
        finally { box.disabled = !vault; }
      };
      row.append(label); el('marks').append(row);
    }
    el('prev').hidden = page === 0; el('next').hidden = first + size >= marks.length;
    el('number').textContent = marks.length > size ? (page + 1) + ' / ' + Math.ceil(marks.length / size) : '';
  }
  async function loadMarks() {
    const version = ++loadNumber, key = el('edition').value;
    marks = []; page = 0; paintMarks();
    el('catalog').textContent = key ? '正在读取摘录…' : '请选择一本书。';
    if (!key) return;
    try {
      const result = await vaults.list(key);
      if (version !== loadNumber) return;
      marks = result;
      el('catalog').textContent = marks.length + ' 条摘录';
      paintMarks();
    } catch (e) { if (version === loadNumber) el('catalog').textContent = e.message; }
  }
  async function records() {
    vault = await vaults.active();
    jobs = vault ? await vaults.jobs(vault.id) : [];
    el('directory').textContent = vault ? '当前目录：' + vault.handle.name : '尚未选择目录';
    el('authorize').hidden = !vault || (await vault.handle.queryPermission({mode:'readwrite'})) === 'granted';
    el('notes').checked = !!vault?.notes; el('auto').checked = !!vault?.auto;
    for (const id of ['notes','auto']) el(id).disabled = !vault;
    const selected = jobs.filter(job => job.selected);
    el('sync').disabled = !selected.length;
    el('records').replaceChildren();
    for (const job of selected) {
      const li = document.createElement('li'), summary = document.createElement('span');
      summary.textContent = (books.get(job.book)?.name || job.book) + ' · ' + job.label + ' — ' + (job.status || '待同步');
      li.append(summary);
      if (job.name) { const filename = document.createElement('p'); filename.textContent = '另存文件 · ' + job.name; li.append(filename); }
      if (job.status?.startsWith('待处理') && job.last) {
        const details = document.createElement('details'), title = document.createElement('summary');
        title.textContent = '核对上次成功的标记块';
        const pre = document.createElement('pre');
        pre.textContent = job.last.block;
        details.append(title, pre); li.append(details);
      }
      const review = document.createElement('button'), panel = document.createElement('div');
      review.textContent = '三方对照'; review.className = 'btn';
      review.onclick = async () => {
        try {
          const snapshot = await vaults.review(vault.id, job.id);
          showExcerptReview(panel, snapshot, async fields => {
            await vaults.accept(snapshot, fields);
            await vaults.sync(false, snapshot.vaultId);
            await records(); await loadMarks();
          });
        } catch (e) { message(e.message); }
      };
      li.append(review, panel);
      const stop = document.createElement('button');
      stop.className = 'btn'; stop.textContent = '停止投递';
      stop.onclick = async () => {
        try {
          await vaults.select(vault.id, job.book, {id:job.annotation, title:job.label}, false);
          await records(); paintMarks();
        } catch (e) { message(e.message); }
      };
      li.append(' ', stop);
      el('records').append(li);
    }
  }
  el('choose').onclick = async () => {
    try {
      const handle = await window.showDirectoryPicker({id:'reader-vault', mode:'readwrite'});
      await vaults.connect(handle);
      await records(); paintMarks(); message('目录已连接');
    } catch (e) { if (e.name !== 'AbortError') message(e.message); }
  };
  el('authorize').onclick = async () => {
    try {
      await vaults.connect(vault.handle);
      await records();
      message('目录授权已恢复，可重试同步');
    } catch (e) { message(e.message); }
  };
  for (const id of ['notes','auto']) el(id).onchange = async () => {
    try {
      await vaults.editVault(vault.id, {[id]:el(id).checked});
      await records();
      message('同步设置已保存');
    } catch (e) { message(e.message); await records(); }
  };
  el('edition').onchange = loadMarks;
  el('prev').onclick = () => { page--; paintMarks(); };
  el('next').onclick = () => { page++; paintMarks(); };
  el('sync').onclick = async () => {
    el('sync').disabled = true; message('正在核对文件…');
    try {
      const result = await vaults.sync(false, vault.id);
      const done = result.filter(j => j.status === '已同步').length;
      message('已同步 ' + done + ' 条，需核对 ' + (result.length - done) + ' 条');
    } catch (e) { message(e.message); }
    finally { await records(); }
  };
  async function refresh() {
    try {
      const key = el('edition').value;
      const data = await vaults.api('/api/books');
      books.clear();
      el('edition').replaceChildren(new Option('请选择作品版本', ''));
      for (const book of data.books) {
        books.set(book.key, book);
        el('edition').add(new Option([book.name, book.author, book.key].filter(Boolean).join(' · '), book.key));
      }
      if (books.has(key)) el('edition').value = key;
      await records(); await loadMarks();
    } catch (e) { message(e.message); }
  }
  el('refresh').onclick = refresh;
  window.addEventListener('excerpt-vault-updated', () => { if (!el('records').querySelector('fieldset,div button')) records().catch(e => message(e.message)); });
  window.addEventListener('excerpt-vault-error', e => message(e.detail));
  if (vaults.supported()) refresh();
  else {
    el('choose').disabled = el('refresh').disabled = true;
    message('此浏览器无法持续写入本机目录。可在支持目录读写的桌面 Chrome 中通过 HTTPS 或本机地址打开，也可从小说笔记导出 Markdown。');
  }
})();
