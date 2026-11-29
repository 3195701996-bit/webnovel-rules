(() => {
  const el = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const gid = params.get('group');
  const target = params.has('kind') ? Object.fromEntries(params) : null;
  if (target) target.local = target.local === '1';
  let group = null, page = 1, pages = 1, sequence = 0, busy = false, undo = null;

  function action(text, click) {
    const button = document.createElement('button');
    button.className = 'btn'; button.type = 'button'; button.textContent = text; button.onclick = click;
    return button;
  }
  function link(text, href) {
    const a = document.createElement('a'); a.className = 'label'; a.href = href; a.textContent = text; return a;
  }
  function row(...children) {
    const div = document.createElement('div'); div.className = 'shelf-row'; div.append(...children); el('rows').append(div);
  }
  function detail(item) {
    if (item.kind === 'manga') {
      const q = new URLSearchParams({source:item.source, id:item.key});
      if (item.local) q.set('catalog', 'local');
      return '/manga_detail?' + q;
    }
    if (item.cached) return '/novel_detail?' + new URLSearchParams({key:item.key, name:item.title});
    if (item.url) return '/novel_detail?' + new URLSearchParams({source_uid:item.source,book_url:item.url,name:item.title});
    return null;
  }
  async function request(path, options) {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '读取失败');
    return data;
  }
  async function load(message = '') {
    const token = ++sequence;
    el('retry').hidden = true;
    try {
      if (gid) {
        const data = await request('/api/shelves/' + encodeURIComponent(gid) + '?' +
          new URLSearchParams({q:el('search').value,page:String(page)}));
        if (token !== sequence) return;
        group = data.group; page = data.page; pages = data.pages;
        el('title').textContent = group.name; el('rows').replaceChildren();
        el('management').hidden = group.builtin; el('pages').hidden = pages <= 1;
        el('page').textContent = page + ' / ' + pages;
        el('prev').disabled = page === 1; el('next').disabled = page === pages;
        for (const item of data.entries) {
          const url = detail(item);
          const label = url ? link(item.title, url) : document.createElement('span');
          if (!url) { label.className = 'label'; label.textContent = item.title + '（本地文件已移除）'; }
          const format = document.createElement('small');
          format.textContent = item.kind === 'manga' ? (item.local ? '漫画 · 本地目录' : '漫画') : '小说';
          row(label, format, action('移出', () => change({op:'remove',id:gid,item}, '已移出分组', item)));
        }
        el('notice').textContent = message || (data.total ? '共 ' + data.total + ' 部' : (el('search').value ? '没有匹配的作品' : '分组为空，可在作品详情中加入。'));
      } else {
        const identity = new URLSearchParams();
        if (target) {
          for (const key of ['kind','key','source','url']) {
            if (target[key]) identity.set(key, target[key]);
          }
        }
        const query = target ? '?' + identity : '';
        const data = await request('/api/shelves' + query);
        if (token !== sequence) return;
        el('rows').replaceChildren();
        for (const g of data.groups) {
          if (target) {
            const label = document.createElement('span'); label.className = 'label'; label.textContent = g.name;
            const toggle = action(g.contains ? '已加入' : '加入', () => change({op:g.contains ? 'remove' : 'add',id:g.id,item:target},
              g.contains ? '已从「' + g.name + '」移出' : '已加入「' + g.name + '」'));
            toggle.setAttribute('aria-pressed', String(g.contains)); toggle.setAttribute('aria-label', g.name + (g.contains ? '，已加入' : '，加入'));
            row(label, toggle);
          } else {
            const count = document.createElement('small'); count.textContent = g.count + ' 部';
            row(link(g.name, '/shelves?' + new URLSearchParams({group:g.id})), count);
          }
        }
        el('notice').textContent = message;
      }
    } catch (error) {
      if (token !== sequence) return;
      el('notice').textContent = error.message; el('retry').hidden = false;
    }
  }
  async function change(body, message, removed) {
    if (busy) return;
    busy = true;
    try {
      await request('/api/shelves', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      if (body.op === 'delete') { location.replace('/shelves'); return; }
      undo = removed || null; el('undo').hidden = !undo;
      if (body.op === 'create') el('name').value = '';
      if (body.op === 'rename') el('rename-form').hidden = true;
      await load(message);
    } catch (error) { el('notice').textContent = error.message; el('retry').hidden = false; }
    finally { busy = false; }
  }
  if (gid) { el('back').href = '/shelves'; el('back').textContent = '← 分组'; }
  else if (target) {
    el('title').textContent = '保存到书架分组'; el('subtitle').hidden = false; el('subtitle').textContent = target.title;
    if (document.referrer && new URL(document.referrer).origin === location.origin) {
      el('back').textContent = '← 返回作品'; el('back').href = document.referrer;
      el('back').onclick = event => { event.preventDefault(); history.back(); };
    }
  }
  el('create').hidden = !!gid; el('search').hidden = !gid;
  el('create').onsubmit = e => { e.preventDefault(); change({op:'create',name:el('name').value}, '分组已就绪'); };
  el('rename').onclick = () => { if (group) { el('rename-form').hidden = false; el('new-name').value = group.name; el('new-name').focus(); } };
  el('cancel-rename').onclick = () => { el('rename-form').hidden = true; };
  el('rename-form').onsubmit = e => { e.preventDefault(); change({op:'rename',id:gid,name:el('new-name').value,revision:group.revision}, '已更新名称'); };
  el('delete').onclick = () => { if (group && confirm('删除「' + group.name + '」分组？其中 ' + group.count + ' 部作品的下载和阅读记录将保留。'))
    change({op:'delete',id:gid,revision:group.revision}); };
  el('undo').onclick = () => { if (undo) change({op:'add',id:gid,item:undo}, '已放回分组'); };
  el('search').oninput = () => { page = 1; load(); }; el('prev').onclick = () => { if (page > 1) { page--; load(); } };
  el('next').onclick = () => { if (page < pages) { page++; load(); } }; el('retry').onclick = () => load();
  window.addEventListener('pageshow', e => { if (e.persisted) load(); });
  load();
})();
