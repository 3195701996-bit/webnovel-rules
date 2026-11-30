// The same source may finish in a different tab. Always read its own persisted report.
(() => {
  const dialog = document.getElementById('sample-dialog');
  const message = document.getElementById('sample-message');
  const record = document.getElementById('sample-record');
  const start = document.getElementById('sample-start');
  const history = document.getElementById('sample-history');
  let generation = 0;
  let timer;
  let url;
  let requestedJob;

  async function refresh(view) {
    try {
      const d = await requestJSON(url);
      if (view !== generation || !dialog.open) return;
      record.replaceChildren();
      const title = [d.book, d.chapter].filter(Boolean).join(' · ');
      for (const text of [...d.lines, title, d.excerpt].filter(Boolean)) {
        const line = document.createElement('p');
        line.textContent = text;
        record.append(line);
      }
      const past = history.querySelector('div');
      past.replaceChildren();
      for (const text of d.history || []) {
        const line = document.createElement('p');
        line.textContent = text;
        past.append(line);
      }
      history.hidden = !past.childElementCount;
      start.disabled = d.running;
      message.textContent = d.running ? '正在取样，可关闭后再查看。' : d.job_error ||
        (requestedJob && d.record_job_id !== requestedJob ? '未取得本次验证记录，请重试。' :
          requestedJob ? '本次验证已完成' : d.lines.length ? '' : '尚无样章记录');
      if (d.running) timer = setTimeout(() => refresh(view), 1000);
    } catch (e) {
      if (view !== generation || !dialog.open) return;
      message.textContent = '读取记录失败 · ' + e.message;
      start.disabled = false;
    }
  }

  window.openSourceSample = (uid, name, manga = false) => {
    clearTimeout(timer);
    url = (manga ? '/api/manga/sources/' : '/api/sources/') + encodeURIComponent(uid) + '/sample-check';
    requestedJob = '';
    history.hidden = true;
    history.open = false;
    document.getElementById('sample-title').textContent = name + (manga ? ' · 验证首图' : ' · 验证样章');
    message.textContent = '读取验证记录…';
    record.replaceChildren();
    start.disabled = true;
    dialog.showModal();
    refresh(++generation);
  };
  const manga = document.getElementById('manga-samples');
  let loadingSources = false;
  manga.ontoggle = async () => {
    if (!manga.open || loadingSources) return;
    loadingSources = true;
    const list = document.getElementById('manga-sample-list');
    list.textContent = '读取漫画源…';
    try {
      const {sources} = await requestJSON('/api/manga/sources');
      list.replaceChildren();
      for (const source of sources) {
        const button = document.createElement('button');
        button.className = 'btn small';
        button.textContent = source.name;
        button.onclick = () => openSourceSample(source.key, source.name, true);
        list.append(button);
      }
      if (!sources.length) list.textContent = '暂无已注册的漫画源';
    } catch (e) {
      list.textContent = '读取失败，可重新展开重试 · ' + e.message;
    } finally {
      loadingSources = false;
    }
  };
  start.onclick = async () => {
    const view = ++generation;
    clearTimeout(timer);
    start.disabled = true;
    message.textContent = '正在启动验证…';
    try {
      const run = await requestJSON(url, {method: 'POST'});
      if (view !== generation || !dialog.open) return;
      requestedJob = run.job_id;
      await refresh(view);
    } catch (e) {
      if (view !== generation || !dialog.open) return;
      message.textContent = e.message;
      start.disabled = false;
    }
  };
  document.getElementById('sample-close').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    generation++;
    clearTimeout(timer);
  });
})();
