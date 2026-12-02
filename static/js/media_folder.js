(() => {
  const el = name => document.getElementById('mf-' + name);
  const panel = document.getElementById('media-folder');
  const once = el('once').querySelector('input');
  const pageSize = 40, mode = {mode:'read'};
  const formats = /\.(txt|epub|cbz|mp3|m4b)$/i;
  let persistent = false;
  let binding, busy = 'init', stopped = false, grantNeeded = false, rows = [], page = 0, errors = 0;
  const selected = new Set();
  const note = message => { el('status').textContent = message; };
  const pending = row => !row.done && !row.unreadable;
  const visibleRows = () => el('filter').value === 'all' ? rows : rows.filter(row => !row.done);
  function buttons() {
    el('pick').hidden = !persistent || !!binding;
    el('pick').disabled = !!busy;
    el('once').hidden = persistent || !('webkitdirectory' in once);
    once.disabled = !!busy;
    el('grant').hidden = !binding || !grantNeeded;
    el('grant').disabled = !!busy;
    el('refresh').hidden = !binding || grantNeeded;
    el('refresh').disabled = !!busy;
    el('remove').hidden = !binding;
    el('remove').disabled = !!busy;
    el('stop').hidden = busy !== 'scan' && busy !== 'import';
    el('stop').disabled = stopped;
    el('stop').textContent = busy === 'import' ? '停止后续导入' : '停止扫描';
    el('import').disabled = !!busy || !selected.size || grantNeeded;
    el('import').textContent = '导入所选文件' + (selected.size ? '（' + selected.size + '）' : '');
    el('page-select').disabled = !!busy || grantNeeded;
    el('clear').disabled = !!busy || !selected.size;
    el('root').textContent = binding ? '已绑定 · ' + binding.handle.name : '';
  }
  function paint() {
    const view = visibleRows();
    page = Math.min(page, Math.max(0, Math.ceil(view.length / pageSize) - 1));
    const items = document.createDocumentFragment();
    for (const row of view.slice(page * pageSize, (page + 1) * pageSize)) {
      const li = document.createElement('li'), label = document.createElement('label');
      const box = document.createElement('input'), line = document.createElement('span');
      box.type = 'checkbox'; box.checked = selected.has(row);
      box.disabled = !!busy || row.unreadable === true || grantNeeded;
      box.onchange = () => { if (box.checked) selected.add(row); else selected.delete(row); buttons(); };
      line.textContent = row.path;
      const meta = document.createElement('small');
      meta.textContent = row.state + (row.size == null ? '' : ' · ' + row.size.toLocaleString() + ' 字节');
      line.append(meta); label.append(box, line); li.append(label);
      if (row.href) {
        const link = document.createElement('a');
        link.href = row.href; link.textContent = '打开书架作品'; li.append(link);
      }
      items.append(li);
    }
    el('list').replaceChildren(items);
    el('review').hidden = !rows.length;
    el('pages').hidden = view.length <= pageSize;
    el('pages').querySelector('span').textContent = (page + 1) + ' / ' + Math.ceil(view.length / pageSize);
    el('prev').disabled = !page;
    el('next').disabled = (page + 1) * pageSize >= view.length;
    const count = rows.filter(pending).length;
    el('badge').textContent = grantNeeded ? '待授权' : count ? '待审核 ' + count : binding ? binding.handle.name : '';
    buttons();
  }
  function reset() {
    rows = []; selected.clear(); errors = 0; page = 0;
    el('filter').value = 'pending';
    paint();
  }
  async function operate(kind, work) {
    if (busy) return;
    busy = kind; stopped = false; paint();
    try { await work(); }
    catch (e) { note(e.name === 'AbortError' ? '已取消。' : e.message || '处理失败，请重试。'); }
    finally { busy = ''; stopped = false; paint(); }
  }
  function checkStop() {
    if (stopped) throw new DOMException('已停止', 'AbortError');
  }
  // Bounded reads also catch changes that preserve size and modification time.
  // Only previously imported or explicitly selected files need a content digest.
  async function digest(file, scanning) {
    const hashes = [], block = 4 * 1024 * 1024;
    for (let at = 0; at < file.size; at += block) {
      if (scanning) checkStop();
      const bytes = await file.slice(at, at + block).arrayBuffer();
      hashes.push(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)));
    }
    const joined = new Uint8Array(hashes.length * 32);
    hashes.forEach((part, i) => joined.set(part, i * 32));
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', joined));
    return Array.from(hash, n => n.toString(16).padStart(2, '0')).join('');
  }
  async function scan() {
    reset();
    grantNeeded = (await binding.handle.queryPermission(mode)) !== 'granted';
    if (grantNeeded) { note('目录读取授权已失效。恢复授权后可继续扫描。'); return; }
    const receipts = new Map((await mediaFolderStore.receipts()).map(row => [row.path, row]));
    const unseen = [];
    let checked = 0, lastUpdate = 0;
    function progress() {
      checkStop();
      if (performance.now() - lastUpdate > 200) {
        lastUpdate = performance.now();
        note('正在扫描，已检查 ' + checked + ' 项，找到 ' + rows.length + ' 个媒体文件…');
      }
    }
    function failed(path, error) {
      ++errors;
      rows.push({path, unreadable:true, state:'无法读取 · ' + (error.message || '请重新扫描')});
    }
    async function walk(dir, prefix) {
      try {
        for await (const entry of dir.values()) {
          ++checked; progress();
          const path = prefix + entry.name;
          if (entry.kind === 'directory') { await walk(entry, path + '/'); continue; }
          if (!formats.test(entry.name)) continue;
          try {
            const file = await entry.getFile(), prior = receipts.get(path);
            const same = prior?.digest && prior.size === file.size && await digest(file, true) === prior.digest;
            const changed = prior && (prior.digest || prior.size !== file.size || prior.modified !== file.lastModified);
            rows.push({path, entry, size:file.size, modified:file.lastModified, done:!!same,
              state:same ? '此前已导入' : changed ? '已变更' : prior ? '待审核' : '新增', href:same ? prior.href : ''});
            if (!prior) unseen.push({path, size:file.size, modified:file.lastModified});
          } catch (e) {
            if (stopped || e.name === 'NotAllowedError') throw e;
            failed(path, e);
          }
          if (unseen.length >= 256) await mediaFolderStore.remember(binding.id, unseen.splice(0));
        }
      } catch (e) {
        if (stopped || e.name === 'NotAllowedError' || !prefix) throw e;
        failed(prefix, e);
      }
    }
    try {
      await walk(binding.handle, '');
      await mediaFolderStore.remember(binding.id, unseen);
      note(rows.length ? '扫描完成，待审核 ' + rows.filter(pending).length + ' 个，读取失败 ' + errors + ' 项。' :
        '扫描完成，这个文件夹及子目录中没有支持的媒体文件。');
    } catch (e) {
      if (stopped) note('已停止扫描。下方仅列出已检查的文件。');
      else {
        reset();
        grantNeeded = (await binding.handle.queryPermission(mode)) !== 'granted';
        note(grantNeeded ? '目录读取授权已失效。' : '无法扫描目录，请重新扫描或移除绑定。' + e.message);
      }
    }
    rows.sort((a, b) => a.path.localeCompare(b.path));
  }
  function scanNow() { return operate('scan', async () => {
    binding = await mediaFolderStore.current();
    if (binding) await scan();
    else { grantNeeded = false; reset(); note('目录绑定已移除。'); }
  }); }
  el('refresh').onclick = scanNow;
  el('stop').onclick = () => { stopped = true; buttons(); };
  el('pick').onclick = () => operate('scan', async () => {
    let handle;
    try { handle = await window.showDirectoryPicker({id:'reader-media', mode:'read'}); }
    catch (error) {
      if (error.name !== 'SecurityError') throw error;
      persistent = false;
      throw Error('浏览器限制了目录授权，请使用单次选择或书架的单文件导入。');
    }
    await mediaFolderStore.exclusive(async () => {
      if (await mediaFolderStore.current()) throw Error('另一页面已绑定目录，请刷新书架。');
      const next = {id:crypto.randomUUID(), handle};
      try { await mediaFolderStore.replace(next); }
      catch (error) {
        if (error.name !== 'DataCloneError' && error.name !== 'QuotaExceededError') throw error;
        persistent = false;
        throw Error('浏览器无法记住这个目录。可使用单次选择文件夹导入。');
      }
      binding = next;
    });
    await scan();
  });
  el('grant').onclick = () => operate('scan', async () => {
    if (await binding.handle.requestPermission(mode) !== 'granted') { note('未取得读取授权，可重试或移除绑定。'); return; }
    await scan();
  });
  el('remove').onclick = () => operate('remove', async () => {
    if (!confirm('移除这个文件夹绑定？原文件和已导入的书架作品都会保留。')) return;
    await mediaFolderStore.exclusive(async () => {
      if ((await mediaFolderStore.current())?.id !== binding.id) throw Error('目录绑定已变化，请刷新。');
      await mediaFolderStore.replace(null);
    });
    binding = null; grantNeeded = false; reset(); note('绑定已移除。原文件与书架作品均已保留。');
  });
  once.onchange = () => {
    reset();
    for (const file of once.files) if (formats.test(file.name)) {
      rows.push({path:file.webkitRelativePath || file.name, file, size:file.size, state:'待审核'});
    }
    once.value = '';
    note(rows.length ? '本次选到 ' + rows.length + ' 个媒体文件，请审核后导入。' : '没有支持的媒体文件。');
    paint();
  };
  el('filter').onchange = () => { page = 0; paint(); };
  el('prev').onclick = () => { --page; paint(); };
  el('next').onclick = () => { ++page; paint(); };
  el('page-select').onclick = () => {
    for (const row of visibleRows().slice(page * pageSize, (page + 1) * pageSize)) if (pending(row)) selected.add(row);
    paint();
  };
  el('clear').onclick = () => { selected.clear(); paint(); };

  async function importSelected() {
    if (binding && (await mediaFolderStore.current())?.id !== binding.id) throw Error('目录绑定已变化，请刷新后重新审核。');
    if (binding && (await binding.handle.queryPermission(mode)) !== 'granted') {
      grantNeeded = true; selected.clear(); throw Error('目录读取授权已失效，请恢复授权。');
    }
    let added = 0, duplicates = 0, failed = 0;
    const total = selected.size, kinds = new Set();
    for (const row of [...selected]) {
      if (stopped) break;
      note('正在导入 ' + (added + duplicates + failed + 1) + ' / ' + total + ' · ' + row.path);
      try {
        const file = row.file || await row.entry.getFile();
        if (row.entry && (row.modified !== file.lastModified || row.size !== file.size)) throw Error('文件已变更，请重新扫描并审核');
        const signature = binding ? await digest(file, false) : null;
        const audio = /\.(mp3|m4b)$/i.test(file.name), comic = /\.cbz$/i.test(file.name);
        const result = audio ? await localMediaImport.audio(file) : await localMediaImport.book(file);
        row.href = audio ? '/audiobooks/' + encodeURIComponent(result.book.id) : comic ?
          favoriteMangaDetailUrl(result, true, 'downloaded') : '/novel_detail?' + new URLSearchParams({key:result.key, catalog:'local'});
        kinds.add(audio ? 'audio' : comic ? 'comic' : 'book');
        row.state = result.created ? '已加入书架' : '书架已有相同文件';
        row.done = true;
        if (result.created) ++added; else ++duplicates;
        if (binding) {
          try { await mediaFolderStore.save({path:row.path, size:file.size, digest:signature, href:row.href}); }
          catch { row.state += ' · 浏览器未保存导入记录'; }
        }
      } catch (e) {
        ++failed; row.state = '导入失败 · ' + e.message;
      }
      selected.delete(row);
    }
    el('filter').value = 'all'; page = 0;
    note((stopped ? '已停止后续导入。' : '') + '新增 ' + added + ' 个，书架已有 ' + duplicates + ' 个，失败 ' + failed + ' 个。');
    if (kinds.has('book')) bookPoller.kick();
    if (kinds.has('comic')) mangaPoller.kick();
    if (kinds.has('audio')) document.getElementById('audio-refresh').click();
  }
  el('import').onclick = () => operate('import', () => binding ? mediaFolderStore.exclusive(importSelected) : importSelected());
  function openFromLink() { if (location.hash === '#media-folder') panel.open = true; }
  openFromLink();
  addEventListener('hashchange', openFromLink);
  async function start() {
    try {
      persistent = !!(window.isSecureContext && window.showDirectoryPicker && window.indexedDB && navigator.locks);
      if (persistent) binding = await mediaFolderStore.current();
    }
    catch { persistent = false; }
    busy = '';
    if (binding) await scanNow();
    else {
      if (!persistent) note('webkitdirectory' in once ? '当前浏览器支持单次选择，下次进入需重新选择文件夹。' :
        '当前浏览器不支持选择目录，可使用书架工具中的单个文件导入。');
      paint();
    }
  }
  addEventListener('pageshow', event => { if (event.persisted && persistent) scanNow(); });
  start();
})();
