(() => {
  const el = id => document.getElementById(id);
  let pairs = [], selected = null, generation = 0;
  function reset(message = '') {
    generation++;
    selected = null;
    el('review').hidden = true;
    el('read').hidden = true;
    el('status').textContent = message;
  }
  function fail(message) {
    el('folder').value = ''; // Allow choosing the same directory after refreshing its files.
    reset(message);
  }
  function buttons() {
    const blocked = !el('warning').hidden && !el('confirm-conflict').checked;
    el('import-page').disabled = blocked;
    el('export-page').disabled = blocked || !selected?.cursor;
  }
  async function digest(bytes) {
    if (!window.crypto?.subtle) throw Error('请从本机 localhost 或 HTTPS 打开书库以校验 PDF 原件。');
    const result = await crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(result), x => x.toString(16).padStart(2, '0')).join('');
  }
  function existingCursor(raw, pages) {
    if (!raw) return null;
    const value = JSON.parse(raw);
    if (!Number.isSafeInteger(value?.page) || value.page < 1 || value.page > pages ||
        !Number.isSafeInteger(value.slot) || value.slot < 0 || value.slot > 3) {
      throw Error('书架原页无效。请先在书架打开本书，再重新选择目录。');
    }
    return value;
  }
  async function preview() {
    reset('正在校验两个文件与书库原件…');
    const current = generation;
    try {
      const {pdf, sidecar} = pairs[Number(el('pair').value)];
      if (pdf.size > 128 * 1024 * 1024 || sidecar.size > KOReaderState.limit) {
        throw Error('支持 128 MiB 以内的 PDF 和 8 MiB 以内的状态文件。');
      }
      const sha = await digest(await pdf.arrayBuffer());
      const key = 'local_pdf_' + sha;
      const response = await fetch('/api/reading-device/pdf/' + key, {cache:'no-store'});
      if (!response.ok) {
        const message = (await response.json().catch(() => ({}))).error;
        throw Error(response.status === 404 ? '书架没有这份原件。请先导入同一版本的 PDF。' : (message || '暂时无法核对书库版本。'));
      }
      const edition = await response.json();
      const bytes = await sidecar.arrayBuffer();
      const fingerprint = await digest(bytes);
      const text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
      const state = KOReaderState.inspect(text, pdf.webkitRelativePath, sha, edition);
      const binding = 'koreader-device-path:' + await digest(new TextEncoder().encode(state.devicePath));
      const bound = localStorage.getItem(binding);
      if (bound && bound !== sha) throw Error('这个设备路径已与另一版 PDF 交换过。请将新版放在单独目录，在 KOReader 打开再关闭后重新选择。');
      const memory = 'pdf-cursor:' + key, journal = 'koreader-exchange:' + key;
      const before = localStorage.getItem(memory), history = localStorage.getItem(journal);
      const cursor = existingCursor(before, state.pages);
      const last = JSON.parse(history);
      const reason = KOReaderState.conflict(last, state, fingerprint, cursor?.page);
      if (current !== generation) return;
      selected = {key, sha, binding, bound, text, sidecar, state, cursor, before, history, last, fingerprint, memory, journal};
      el('title').textContent = edition.title;
      el('path').textContent = state.devicePath;
      el('edition').textContent = sha;
      el('device-page').textContent = '第 ' + state.page + ' / ' + state.pages + ' 页';
      el('library-page').textContent = cursor ? '第 ' + cursor.page + ' / ' + state.pages + ' 页' : '尚未阅读';
      el('reason').textContent = reason;
      el('warning').hidden = !reason;
      el('confirm-conflict').checked = false;
      el('review').hidden = false;
      el('status').textContent = '';
      buttons();
    } catch (err) {
      if (current === generation) fail(err.message);
    }
  }
  el('folder').onchange = () => {
    reset();
    const files = new Map(Array.from(el('folder').files, f => [f.webkitRelativePath, f]));
    pairs = [];
    for (const [path, pdf] of files) {
      if (!/\.pdf$/i.test(path)) continue;
      const sidecar = files.get(path.slice(0, -4) + '.sdr/metadata.pdf.lua');
      if (sidecar) pairs.push({pdf, sidecar});
    }
    pairs.sort((a,b) => a.pdf.webkitRelativePath.localeCompare(b.pdf.webkitRelativePath));
    el('pair').replaceChildren(...pairs.map(({pdf}, i) => new Option(pdf.webkitRelativePath, i)));
    el('choose').hidden = !pairs.length;
    if (pairs.length) preview();
    else el('status').textContent = '未找到并排的 PDF 和 .sdr/metadata.pdf.lua。请检查 KOReader 将书籍状态保存在书旁，并选择它们的上级目录。';
  };
  el('pair').onchange = preview;
  el('confirm-conflict').onchange = buttons;
  el('cancel').onclick = () => {
    el('folder').value = '';
    pairs = [];
    el('choose').hidden = true;
    reset('已取消。');
  };

  async function apply(exporting) {
    const s = selected;
    if (!s || (exporting ? el('export-page') : el('import-page')).disabled) return;
    el('import-page').disabled = el('export-page').disabled = true;
    let newCursor;
    try {
      const fresh = await digest(await s.sidecar.arrayBuffer());
      if (selected !== s) return;
      if (fresh !== s.fingerprint || localStorage.getItem(s.memory) !== s.before ||
          localStorage.getItem(s.journal) !== s.history || localStorage.getItem(s.binding) !== s.bound) {
        throw Error('核对后位置已改变。请重新选择最新目录并核对两端原页。');
      }
      const target = exporting ? s.cursor.page : s.state.page;
      const receipt = exporting ? crypto.randomUUID() : s.state.receipt;
      const superseded = new Set(s.last?.superseded || []);
      if (s.last?.digest) superseded.add(s.last.digest);
      if (exporting) superseded.add(fresh);
      else superseded.delete(fresh);
      const record = {page:target, receipt, digest:fresh, superseded:[...superseded].slice(-32)};
      let blob;
      if (exporting) {
        const output = KOReaderState.exported(s.text, s.state, target, s.sha, receipt);
        blob = new Blob([output], {type:'application/octet-stream'});
      } else {
        newCursor = JSON.stringify({...s.cursor, page:target, columns:s.cursor?.columns === true,
          slot:s.cursor?.page === target ? s.cursor.slot : 0});
        localStorage.setItem(s.memory, newCursor);
      }
      localStorage.setItem(s.binding, s.sha);
      localStorage.setItem(s.journal, JSON.stringify(record));
      if (blob) {
        const url = URL.createObjectURL(blob), link = document.createElement('a');
        link.download = 'metadata.pdf.lua'; link.href = url; link.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      }
      el('folder').value = '';
      el('choose').hidden = true;
      reset(exporting ? '已生成第 ' + target + ' 页的状态文件。请放回设备并重新开书核对。'
                     : '已将此浏览器的书架位置设为第 ' + target + ' 页。');
      el('read').href = '/reader/' + s.key;
      el('read').hidden = false;
    } catch (err) {
      if (newCursor && localStorage.getItem(s.memory) === newCursor) {
        if (s.before === null) localStorage.removeItem(s.memory);
        else localStorage.setItem(s.memory, s.before);
      }
      if (selected === s) fail(err.name === 'NotReadableError' ? '设备文件已改变。请重新选择目录。' : err.message);
    }
  }
  el('import-page').onclick = () => apply(false);
  el('export-page').onclick = () => apply(true);
})();
