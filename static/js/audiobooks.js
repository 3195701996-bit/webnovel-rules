window.audioBookTime = function(ms, precise = false) {
  const seconds = Math.floor(ms / 1000);
  const pad = n => String(n).padStart(2, '0');
  const hour = Math.floor(seconds / 3600);
  const base = (hour ? hour + ':' : '') + pad(Math.floor(seconds / 60) % 60) + ':' + pad(seconds % 60);
  return precise && ms % 1000 ? base + '.' + String(ms % 1000).padStart(3, '0') : base;
};

(() => {
  const id = s => document.getElementById(s);
  const file = id('audio-file');
  if (!file) return;
  const ok = id('audio-confirm'), cancel = id('audio-cancel'), status = id('audio-import-status');
  let pending = null, upload = null, listing = 0;
  async function api(url, opts) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(data.error || 'HTTP ' + res.status);
    return data;
  }
  async function refresh() {
    const seq = ++listing;
    try {
      const {books} = await api('/api/audiobooks');
      if (seq !== listing) return;
      const fragment = document.createDocumentFragment();
      for (const b of books) {
        const row = document.createElement('article'), info = document.createElement('div');
        const name = document.createElement('a'), meta = document.createElement('p');
        row.className = 'recent-work';
        name.textContent = b.title;
        name.href = '/audiobooks/' + encodeURIComponent(b.id);
        meta.textContent = [b.filename, window.audioBookTime(b.duration_ms), '版本 ' + b.id.slice(0,10),
          b.last_played ? '续听 ' + window.audioBookTime(b.position_ms) : '尚未收听'].join(' · ');
        info.append(name, meta);
        row.append(info); fragment.append(row);
      }
      id('audio-works').replaceChildren(fragment);
      id('audio-list-state').textContent = books.length ? '共 ' + books.length + ' 部有声书' : '还没有本地有声书。';
    } catch (e) {
      if (seq === listing) id('audio-list-state').textContent = '有声书列表加载失败：' + e.message;
    }
  }

  async function clear() {
    upload?.abort(); upload = null;
    const token = pending?.token;
    pending = null; ok.hidden = cancel.hidden = true;
    if (token) await api('/api/audiobooks/preview/' + encodeURIComponent(token), {method:'DELETE'});
  }
  async function previewSelection() {
    const f = file.files[0];
    const previous = clear();
    const controller = new AbortController();
    upload = controller;
    try {
      await previous;
      if (controller.signal.aborted || !f) return;
      if (!/\.(mp3|m4b|zip)$/i.test(f.name) || !f.size || f.size > 2 * 1024 ** 3) throw Error('请选择非空的 MP3、M4B 或 DAISY ZIP，最大 2 GiB');
      cancel.hidden = false;
      status.textContent = '正在核对 ' + f.name + '…';
      const form = new FormData(); form.append('file', f);
      const data = await api('/api/audiobooks/preview', {method:'POST',body:form,signal:controller.signal});
      if (controller.signal.aborted) return;
      pending = data;
      const b = data.book;
      status.textContent = [b.title, b.filename, window.audioBookTime(b.duration_ms), b.chapters.length ?
        b.chapters.length + ' 章（' + b.chapters.slice(0,3).map(c => c.title).join('、') + '）' : '无内嵌章标',
        data.existing ? '书架已有相同文件，将保留续听位置。' : '等待确认加入书架。'].join(' · ');
      ok.hidden = false; ok.focus({preventScroll:true});
    } catch (e) {
      if (!controller.signal.aborted) {
        status.textContent = '预览失败：' + e.message;
        cancel.hidden = true; file.value = '';
      }
    }
  }
  file.addEventListener('change', previewSelection);
  if (file.files.length) previewSelection();
  cancel.onclick = async () => {
    file.value = '';
    try { await clear(); status.textContent = '已取消导入'; }
    catch (e) { status.textContent = '暂存清理失败：' + e.message + '。未确认的文件会过期。'; }
    file.focus();
  };
  ok.onclick = async () => {
    if (!pending || ok.disabled) return;
    file.disabled = ok.disabled = cancel.disabled = true;
    try {
      const data = await api('/api/audiobooks/import', {method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({token:pending.token})});
      status.textContent = data.created ? '已加入书架。' : '该文件已在书架，已保留续听位置。';
      pending = null; file.value = ''; ok.hidden = cancel.hidden = true;
      await refresh();
      const added = id('audio-works').querySelector('a[href="/audiobooks/' + data.book.id + '"]');
      added?.focus();
    } catch (e) { status.textContent = '导入未确认：' + e.message; }
    finally { file.disabled = ok.disabled = cancel.disabled = false; }
  };
  id('audio-refresh').onclick = refresh;
  window.addEventListener('pageshow', ev => { if (ev.persisted) refresh(); });
  refresh();
})();
