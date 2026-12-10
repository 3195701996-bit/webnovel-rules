(() => {
  'use strict';
  const id = key => document.getElementById(key);
  const api = '/api/private-files';
  const kind = id('shell-main').dataset.kind;
  let history = [], cursor = '', nextCursor = '';
  let root = null, path = [], generation = 0, selected = null, committing = false;
  const status = msg => { id('status').textContent = msg; };
  async function call(url, method = 'GET', data) {
    const res = await fetch(url, {method, cache:'no-store',
      ...(data ? {headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)} : {})});
    const json = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(json.error || '请求失败，请重试');
    return json;
  }
  function button(label, action) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'btn'; b.textContent = label; b.onclick = action;
    return b;
  }
  function row(list, ...children) {
    const li = document.createElement('li'); li.append(...children); list.append(li);
    return li;
  }
  function cancelUrl(token) { return api + '/transfers/' + token + '/cancel'; }
  async function cancel() {
    if (committing) return;
    const job = selected;
    selected = null; id('selection').hidden = true;
    if (job?.token) await call(cancelUrl(job.token), 'POST');
  }
  id('cancel').onclick = async () => {
    try { await cancel(); status('已取消，作品未加入书架'); }
    catch (e) { status('未收到取消回执：' + e.message); }
  };
  window.addEventListener('pagehide', () => {
    ++generation;
    if (!committing && selected?.token) navigator.sendBeacon(cancelUrl(selected.token));
    if (!committing) { selected = null; id('selection').hidden = true; }
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      committing = false; id('browser').inert = false;
      id('cancel').disabled = id('publish').disabled = false;
      status('');
    }
  });

  async function choose(file) {
    if (committing || selected) return;
    const job = {token:null};
    selected = job; id('open').hidden = true; status('');
    id('selection').hidden = false; id('chosen').textContent = file.name;
    id('publish').hidden = true; id('step').textContent = '正在取回所选文件…';
    try {
      const result = await call(api + '/' + root.id + '/select', 'POST',
        {path:[...path, file.name], size:file.size, etag:file.etag});
      job.token = result.token;
      if (selected !== job) { await call(cancelUrl(job.token), 'POST'); return; }
      const ready = await call(api + '/transfers/' + job.token + '/fetch', 'POST');
      if (selected !== job) return;
      job.review = ready.review;
      if (job.review) {
        const r = job.review;
        const states = {new:'确认后加入本机书库。', identical:'本机已有相同文件，保留本机阅读进度。',
          conflict:'本机同一作品已有不同内容，保留本机版本。'};
        const labels = {progress:'续读位置',history:'漫画进度',bookmarks:'书签',annotations:'笔记',favorite:'收藏',
          shelves:'分组',intent:'阅读状态',keep:'清洗例外',subscription:'追更记录',display:'显示设置'};
        const records = r.records.map(k => labels[k] || k).join('、') || '无';
        const conflicts = r.conflicts.map(k => labels[k] || k).join('、');
        id('step').textContent = r.title + ' · ' + r.files + ' 个文件。随书记录：' + records + '。' +
          states[r.status] + (conflicts ? ' 已有不同记录：' + conflicts + '。' : '');
        id('publish').textContent = '确认导入转移包';
        id('publish').hidden = r.status === 'conflict';
      } else {
        id('step').textContent = '已取回 ' + ready.bytes + ' 字节，可加入本地书架离线阅读。';
        id('publish').textContent = '加入书架'; id('publish').hidden = false;
      }
    } catch (e) {
      if (selected === job) { id('selection').hidden = true; selected = null; status(e.message); }
    }
  }
  async function readComic(file) {
    if (committing || selected) return;
    const turn = ++generation;
    committing = true;
    id('browser').inert = true;
    id('open').hidden = true;
    status('正在读取画册目录，不会先下载整本…');
    try {
      const book = await call(api + '/' + root.id + '/read', 'POST',
        {path:[...path, file.name], size:file.size, etag:file.etag});
      if (turn !== generation) return;
      location.assign('/manga_detail?' + new URLSearchParams({source:book.source, id:book.id, catalog:'full'}));
    } catch (e) { status(e.message); }
    finally { committing = false; id('browser').inert = false; }
  }
  id('publish').onclick = async () => {
    if (!selected?.token || committing) return;
    committing = true; id('cancel').disabled = id('publish').disabled = true;
    try {
      const saved = await call(api + '/transfers/' + selected.token + '/import', 'POST',
        selected.review ? {revision:selected.review.revision} : undefined);
      const dest = saved.source ? '/manga_detail?' + new URLSearchParams({source:saved.source,id:saved.key,catalog:'local'})
        : '/novel_detail?' + new URLSearchParams({key:saved.key,catalog:'local'});
      id('open').href = dest; id('open').hidden = false;
      id('open').textContent = '打开本地作品';
      selected = null; id('selection').hidden = true;
      status(saved.created ? '已加入本地书架' : '书架已有相同副本，已保留阅读进度');
    } catch (e) { status(e.message); }
    finally { committing = false; id('cancel').disabled = id('publish').disabled = false; }
  };

  function render(result) {
    const items = result.items;
    id('browser').inert = false;
    nextCursor = result.next_cursor || '';
    id('pages').hidden = !history.length && !nextCursor;
    id('number').textContent = '第 ' + (history.length + 1) + ' 页';
    id('prev').disabled = !history.length;
    id('next').disabled = !nextCursor;
    id('browser').hidden = false; id('path').textContent = [root.name,...path].join(' / ');
    id('up').disabled = !path.length; id('files').replaceChildren();
    for (const item of items) {
      if (!item.folder && item.name.toLowerCase().endsWith('.cbz') && kind === 'smb') {
        const title = document.createElement('strong'); title.textContent = item.name;
        title.className = 'file-name';
        const read = button('逐页阅读', () => readComic(item));
        read.setAttribute('aria-label', '逐页阅读 · ' + item.name);
        const take = button('取回整本', () => choose(item));
        take.setAttribute('aria-label', '取回 · ' + item.name);
        row(id('files'), title, read, take).className = 'comic-file';
        continue;
      }
      const actions = [button((item.folder ? '目录 · ' : '取回 · ') + item.name,
        () => item.folder ? browse(root,[...path,item.name]) : choose(item))];
      row(id('files'), ...actions);
    }
    status(items.length ? '' : nextCursor ? '本页没有支持的作品，可查看下一页。' : '本页没有可浏览的文件夹或支持的作品。');
  }
  async function browse(location, next, token = '', prior = []) {
    if (committing) return;
    const turn = ++generation;
    try {
      await cancel();
      if (generation !== turn) return;
      id('open').hidden = true;
      id('browser').inert = true;
      status('正在读取目录…');
      const result = await call(api + '/' + location.id + '/browse', 'POST', {path:next, cursor:token});
      if (generation === turn) {
        root = location; path = next; cursor = token; history = prior;
        render(result);
      }
    } catch (e) { if (generation === turn) status(e.message); }
    finally { if (generation === turn) id('browser').inert = false; }
  }
  id('next').onclick = () => browse(root, path, nextCursor, [...history, cursor]);
  id('prev').onclick = () => browse(root, path, history[history.length - 1], history.slice(0,-1));
  id('up').onclick = () => browse(root,path.slice(0,-1));
  id('reload').onclick = () => browse(root,path);
  async function locations() {
    const data = await call(api + '?kind=' + kind);
    const list = id('locations'); list.replaceChildren();
    for (const item of data.items) row(list, button(item.name, () => browse(item,[])), button('移除 ' + item.name, async () => {
      if (committing || !window.confirm('移除保存的位置及凭据？已入架的作品仍可阅读。')) return;
      try {
        if (root?.id === item.id) {
          ++generation; await cancel(); root = null; path = []; id('browser').hidden = true;
        }
        await call(api + '/' + item.id,'DELETE'); await locations(); status('位置已移除');
      } catch (e) { status(e.message); }
    }));
    if (!data.items.length) { list.textContent = '暂无已授权的位置'; id('add').open = true; }
  }
  id('connect').onsubmit = async event => {
    event.preventDefault();
    if (committing) return;
    const form = event.target, save = form.querySelector('button');
    if (save.disabled) return;
    const turn = ++generation;
    const data = Object.fromEntries(new FormData(form));
    data.kind = kind;
    if (kind === 's3') { form.elements.session.value = ''; form.elements.username.value = ''; }
    form.elements.password.value = ''; save.disabled = true; status('正在验证授权目录…');
    try {
      const added = await call(api,'POST',data);
      await locations(); form.reset(); id('add').open = false;
      if (generation === turn) {
        await cancel(); root = added; path = []; id('open').hidden = true; history = []; cursor = ''; render(added);
      }
    } catch (e) { status(e.message); }
    finally { save.disabled = false; }
  };
  locations().catch(e => status(e.message));
})();
