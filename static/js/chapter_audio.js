(async () => {
  const el = id => document.getElementById(id);
  const key = el('shell-main').dataset.key;
  const url = '/api/books/' + encodeURIComponent(key) + '/chapter-audio';
  const storageKey = 'chapter-audio:' + key;
  let edition, job, run, busy = false, stopping = false, page = 1, pages = 0, query = '', requestId = 0;
  let chosen = new Set();
  const voice = el('voice');
  async function api(path, body) {
    const res = await fetch(url + path, {cache:'no-store', method:body ? 'POST' : 'GET',
      headers:body ? {'Content-Type':'application/json'} : {}, body:body && JSON.stringify(body)});
    const result = await res.json();
    if (!res.ok) throw Error(result.error || '无法读取本机导出记录。');
    return result;
  }
  function remember() {
    localStorage.setItem(storageKey, JSON.stringify({edition, voice:voice.value, chapters:[...chosen], job}));
  }
  function controls() {
    el('settings').disabled = busy || !voice.value;
    el('prev').disabled = page <= 1;
    el('next').disabled = page >= pages;
    el('count').textContent = '已选 ' + chosen.size + ' / 24 章';
    el('start').disabled = busy || !voice.value || !chosen.size;
    el('cancel').hidden = !busy || !run;
    el('cancel').disabled = stopping;
    el('clear').disabled = busy || !voice.value;
  }
  function changed() {
    job = null; el('tracks').replaceChildren(); el('status').textContent = '';
    el('start').textContent = '生成所选章节'; remember(); controls();
  }
  function showTracks(tracks) {
    el('start').textContent = tracks.every(t => t.ready) ? '核对已生成章节' : '继续生成未完成章节';
    el('tracks').replaceChildren(...tracks.map(track => {
      const row = document.createElement('li');
      if (track.ready) {
        const link = document.createElement('a');
        link.href = url + '/' + job + '/' + track.index + '.m4b';
        link.textContent = '下载 ' + track.name; row.append(link);
      } else row.textContent = track.name + ' · 待生成';
      return row;
    }));
  }
  async function catalog(number, initial = false) {
    const serial = ++requestId;
    const data = await api('?' + new URLSearchParams({page:number, q:query, voices:initial ? '1' : '0'}));
    if (serial !== requestId) return;
    if (initial) {
      for (const v of data.voices) voice.add(new Option(v.name + ' · ' + v.locale, v.name));
      let saved;
      try { saved = JSON.parse(localStorage.getItem(storageKey)); } catch {}
      if (saved?.edition === data.edition && Array.isArray(saved.chapters)) {
        chosen = new Set(saved.chapters); job = saved.job;
        if (data.voices.some(v => v.name === saved.voice)) voice.value = saved.voice;
      }
      if (job) {
        try {
          const result = await api('/' + job);
          showTracks(result.tracks);
          el('status').textContent = result.tracks.every(t => t.ready) ? '所选章节已完成。' : '已保留完成的章节。';
        } catch (error) { job = null; el('status').textContent = error.message; }
      }
      if (data.notice) el('status').textContent = data.notice;
    } else if (edition !== data.edition) {
      location.reload(); return;
    }
    edition = data.edition; page = data.page; pages = data.pages;
    el('book').textContent = data.title;
    el('pages').textContent = pages ? page + ' / ' + pages : '没有匹配章节';
    el('chapters').replaceChildren(...data.items.map(item => {
      const label = document.createElement('label'), box = document.createElement('input');
      box.type = 'checkbox'; box.checked = chosen.has(item.url);
      box.disabled = Boolean(item.unavailable) && !box.checked;
      box.onchange = () => {
        if (box.checked && chosen.size >= 24) {
          box.checked = false; el('status').textContent = '每次最多选择 24 章。'; return;
        }
        if (box.checked) chosen.add(item.url); else chosen.delete(item.url);
        if (item.unavailable) box.disabled = !box.checked;
        changed();
      };
      label.append(box, ' ' + [item.index, item.title, item.unavailable].filter(Boolean).join(' · '));
      return label;
    })); controls();
  }
  const error = e => { el('status').textContent = e.message; };
  el('filter').onsubmit = e => { e.preventDefault(); query = el('query').value; catalog(1).catch(error); };
  el('prev').onclick = () => catalog(page - 1).catch(error);
  el('next').onclick = () => catalog(page + 1).catch(error);
  voice.onchange = changed;
  el('start').onclick = async () => {
    busy = true; controls(); el('status').textContent = '正在核对本地正文…';
    let attempt;
    try {
      const result = await api('', {edition, chapters:[...chosen], voice:voice.value});
      job = result.job; run = attempt = result.attempt; remember(); controls();
      let tracks = result.tracks;
      showTracks(tracks);
      while (tracks.some(t => !t.ready) && run === attempt) {
        el('status').textContent = '正在生成 ' + tracks.find(t => !t.ready).name;
        const next = await api('/' + job + '/next', {attempt});
        if (run !== attempt || stopping) return;
        tracks = next.tracks; showTracks(tracks);
        if (next.busy) await new Promise(resolve => setTimeout(resolve, 600));
      }
      if (run === attempt) el('status').textContent = '所选章节已完成。';
    } catch (e) { if (run === attempt && !stopping) error(e); }
    finally {
      if (run === attempt && !stopping) {
        run = undefined; busy = false; controls();
      }
    }
  };
  el('cancel').onclick = async () => {
    stopping = true; controls();
    try {
      const stopped = await api('/' + job + '/cancel', {attempt:run});
      showTracks(stopped.tracks);
      el('status').textContent = stopped.tracks.every(t => t.ready) ? '所选章节已完成。' : '已取消，已完成章节可下载。';
    } catch (e) { error(e); }
    finally {
      run = undefined; stopping = false; busy = false; controls();
    }
  };
  el('clear').onclick = async () => {
    if (!confirm('清理这本书在主机暂存的导出音频？已经下载的文件会保留。')) return;
    busy = true; controls();
    try {
      const response = await fetch(url + '/cache', {method:'DELETE'});
      if (!response.ok) throw Error((await response.json()).error);
      changed(); el('status').textContent = '本书的导出音频暂存已清理。';
    } catch (e) { error(e); }
    finally { busy = false; controls(); }
  };
  await catalog(1, true).catch(error);
})();
