(() => {
  const el = id => document.getElementById(id);
  const labels = {reading:'在读', paused:'暂停', dropped:'弃读'};
  const params = new URLSearchParams(location.search);
  const item = params.has('kind') ? Object.fromEntries(params) : null;
  if (item) item.local = item.local === '1';
  let status = Object.hasOwn(labels, params.get('status')) ? params.get('status') : 'reading';
  let page = Math.max(1, Number(params.get('page')) || 1), seq = 0, saving = false;
  el('query').value = params.get('q') || '';
  function button(name, handler) {
    const b = document.createElement('button');
    b.className = 'btn'; b.textContent = name; b.type = 'button'; b.onclick = handler; return b;
  }
  function editor(work) {
    const q = new URLSearchParams({kind:work.kind, key:work.key, title:work.title});
    if (work.source) q.set('source', work.source);
    if (work.url) q.set('url', work.url);
    if (work.local) q.set('local', '1');
    location.assign('/reading-status?' + q);
  }
  function showWork(work) {
    const box = document.createElement('article');
    const info = document.createElement('div'), format = document.createElement('small');
    const url = work.kind === 'manga' ? '/manga_detail?' + new URLSearchParams({
      source:work.source,id:work.key,...(work.local ? {catalog:'local'} : {})
    }) : work.cached ? '/novel_detail?' + new URLSearchParams({key:work.key,name:work.title}) :
      work.url ? '/novel_detail?' + new URLSearchParams({source_uid:work.source,book_url:work.url,name:work.title}) : '';
    const title = document.createElement(url ? 'a' : 'span');
    if (url) title.href = url;
    title.textContent = work.title;
    format.textContent = work.kind === 'manga' ? '漫画 · ' + work.source : (url ? '小说' : '小说 · 本地文件已移除');
    const edit = button('更改状态', () => editor(work));
    edit.setAttribute('aria-label', '更改《' + work.title + '》的阅读状态');
    info.append(title, format); box.append(info, edit); return box;
  }
  async function api(query, options) {
    const response = await fetch('/api/reading-status' + query, options);
    const body = await response.json();
    if (!response.ok) throw Error(body.error || '读取失败');
    return body;
  }
  function report(error) {
    el('message').textContent = error.message; el('retry').hidden = false;
  }
  async function change(next, revision) {
    if (saving) return;
    saving = true;
    for (const b of el('choices').children) b.disabled = true;
    try {
      await api('', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({item,status:next,revision})});
      await load();
    } catch (error) { report(error); }
    finally { saving = false; }
  }
  async function load() {
    const current = ++seq;
    el('retry').hidden = true; el('message').textContent = '正在读取…';
    el('choices').replaceChildren(); el('entries').replaceChildren(); el('pages').hidden = true;
    try {
      if (item) {
        const data = await api('?' + params);
        if (seq !== current) return;
        el('message').textContent = '当前状态 · ' + (labels[data.status] || '未开始');
        for (const [code, label] of Object.entries(labels)) {
          const b = button(label, () => change(code, data.revision));
          b.disabled = code === data.status; b.setAttribute('aria-pressed', String(b.disabled));
          el('choices').append(b);
        }
      } else {
        const q = new URLSearchParams({status,page:String(page),q:el('query').value});
        history.replaceState(null, '', '/reading-status?' + q);
        for (const b of el('filters').children) b.setAttribute('aria-pressed', String(b.dataset.code === status));
        const data = await api('?' + q);
        if (seq !== current) return;
        page = data.page;
        el('entries').replaceChildren(...data.entries.map(showWork));
        el('message').textContent = data.total ? '共 ' + data.total + ' 部' : '没有符合条件的作品';
        el('pages').hidden = data.pages <= 1; el('page').textContent = page + ' / ' + data.pages;
        el('prev').disabled = page <= 1; el('next').disabled = page >= data.pages;
      }
    } catch (error) { if (seq === current) report(error); }
  }
  if (item) {
    el('title').textContent = item.title || item.key; el('query').hidden = true; el('filters').hidden = true;
    el('back').textContent = '← 返回'; el('back').href = '/reading-status';
    if (document.referrer && new URL(document.referrer).origin === location.origin)
      el('back').onclick = event => { event.preventDefault(); history.back(); };
  } else {
    for (const [code, label] of Object.entries(labels)) {
      const b = button(label, () => { status = code; page = 1; load(); });
      b.dataset.code = code; el('filters').append(b);
    }
  }
  el('prev').onclick = () => { page--; load(); }; el('next').onclick = () => { page++; load(); };
  el('query').oninput = () => { page = 1; load(); }; el('retry').onclick = load;
  window.addEventListener('pageshow', e => { if (e.persisted) load(); });
  load();
})();
