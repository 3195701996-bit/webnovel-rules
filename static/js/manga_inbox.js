(() => {
  'use strict';
  const labels = {main:'新增正篇', extra:'新增番外', gap:'较早未读', repair:'本地缺页', review:'待核对', failed:'检查失败'};
  const byId = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  let kind = Object.hasOwn(labels, params.get('kind')) ? params.get('kind') : 'main';
  let page = Math.max(1, Number.parseInt(params.get('page'),10) || 1);
  let requestId = 0, checking = false, pendingSearch, pollTimer;
  byId('search').value = params.get('q') || '';
  function button(label, run) {
    const el = document.createElement('button'); el.type = 'button'; el.className = 'btn small';
    el.textContent = label; el.onclick = run; return el;
  }
  function link(label, path, values) {
    const el = document.createElement('a'); el.className = 'btn small'; el.textContent = label;
    el.href = path + '?' + new URLSearchParams(values); return el;
  }
  async function json(path, options) {
    const response = await fetch(path, {cache:"no-store", ...options});
    const data = await response.json();
    if (!response.ok || data.ok === false) throw new Error(data.error || '请求失败');
    return data;
  }
  function row(item) {
    const article = document.createElement('article');
    const title = document.createElement('h2'); title.textContent = item.title;
    const label = document.createElement('p');
    label.textContent = item.reason || item.label || '未命名章节';
    const actions = document.createElement('div'); actions.className = 'actions';
    const identity = {source:item.source,cid:item.comic_id,title:item.title};
    if (kind === 'failed') actions.append(button('重试这部', () => check(item)));
    else if (kind !== 'review') {
      if (kind !== 'repair') actions.append(link('阅读这话','/manga_reader',
        {...identity, chapter_id:item.chapter_id,ch:String(item.index),pg:'1'}));
      if (item.local_status === 'complete') {
        const local = document.createElement('span'); local.textContent = '已缓存'; actions.append(local);
      } else {
        actions.append(link(item.local_status === 'partial' ? '补齐这话' : '下载这话','/manga_download',
          {...identity,mode:'single',chid:item.chapter_id,ch:item.label}));
      }
    }
    actions.append(link('查看目录','/manga_detail',{source:item.source,id:item.comic_id}));
    article.append(title,label,actions); return article;
  }
  function controls(counts) {
    const nav = byId('kinds');
    if (!nav.children.length) for (const [key,label] of Object.entries(labels)) {
      const el = button(label, () => {kind = key; page = 1; load();}); el.dataset.kind = key; nav.append(el);
    }
    for (const el of nav.children) {
      const key = el.dataset.kind; el.textContent = labels[key] + (counts ? ' ' + counts[key] : '');
      el.setAttribute('aria-pressed', String(key === kind));
    }
  }
  async function load() {
    const id = ++requestId;
    const query = new URLSearchParams({kind,page:String(page),q:byId('search').value.trim()});
    history.replaceState(null,'','?' + query); controls();
    byId('results').replaceChildren(); byId('pagination').hidden = true; byId('summary').textContent = '正在读取…';
    try {
      const data = await json('/api/manga/inbox?' + query);
      if (id !== requestId) return;
      page = data.page; controls(data.counts);
      byId('results').replaceChildren(...data.items.map(row));
      const unit = kind === 'failed' ? ' 部' : ' 章';
      byId('summary').textContent = (data.total ? data.total + unit : '暂无' + labels[kind])
        + (data.pending ? ' · ' + data.pending + ' 部收藏待建立追更目录' : '');
      byId('pagination').hidden = page === 1 && !data.has_more;
      byId('page').textContent = '第 ' + page + ' 页'; byId('prev').disabled = page <= 1;
      byId('next').disabled = !data.has_more;
    } catch (error) {
      if (id !== requestId) return;
      byId('summary').textContent = error.message; byId('results').append(button('重试读取',load));
    }
  }
  async function watch() {
    try {
      const data = await json('/api/manga/favorites/check-updates/status');
      checking = data.running; byId('check').disabled = checking;
      if (checking) {
        byId('notice').textContent = '正在检查 ' + data.checked + ' / ' + data.total;
        pollTimer = setTimeout(watch,700);
      } else {
        byId('notice').textContent = data.total ? '检查完成 · ' + data.succeeded + ' 部成功，' + data.failed + ' 部失败' : '';
        globalThis.favoriteChapterNotifications?.refresh();
        await load();
      }
    } catch (error) {
      checking = false; byId('check').disabled = false; byId('notice').textContent = error.message;
    }
  }
  async function check(item) {
    if (checking) return;
    checking = true; byId('check').disabled = true;
    try {
      const suffix = item ? '/' + encodeURIComponent(item.source) + '/' + encodeURIComponent(item.comic_id) : '';
      await json('/api/manga/favorites/check-updates' + suffix,{method:'POST'}); await watch();
    } catch (error) {
      checking = false; byId('check').disabled = false; byId('notice').textContent = error.message;
    }
  }
  byId('prev').onclick = () => {page--;load();};
  byId('next').onclick = () => {page++;load();};
  byId('search').oninput = () => {clearTimeout(pendingSearch);page=1;pendingSearch=setTimeout(load,180);};
  byId('check').onclick = () => check(null);
  window.addEventListener('pagehide', () => {clearTimeout(pollTimer);clearTimeout(pendingSearch);});
  window.addEventListener('pageshow', event => {if (event.persisted) watch();});
  controls(); load();
  json('/api/manga/favorites/check-updates/status').then(status => {if (status.running) watch();}).catch(()=>{});
})();
