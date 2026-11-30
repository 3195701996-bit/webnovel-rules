(() => {
  const el = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const gid = params.get('group');
  const target = params.has('kind') ? Object.fromEntries(params) : null;
  if (target) target.local = target.local === '1';
  let group = null, page = 1, pages = 1, sequence = 0, busy = false, undo = null;

  let showHidden = false, arranging = false, moving = null;
  function action(text, click) {
    const button = document.createElement('button');
    button.className = 'btn'; button.type = 'button'; button.textContent = text; button.onclick = click;
    return button;
  }
  function link(text, href) {
    const a = document.createElement('a'); a.className = 'label'; a.href = href; a.textContent = text; return a;
  }
  function row(...children) {
    const div = document.createElement('div'); div.className = 'shelf-row'; div.append(...children); el('rows').append(div); return div;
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
  function workLabel(item) {
    const url = detail(item);
    if (url) return link(item.title, url);
    const label = document.createElement('span');
    label.className = 'label'; label.textContent = item.title + '（本地文件已移除）';
    return label;
  }
  function moveWork(item, position, revision) {
    return change({op:'move', id:gid, item, position, revision}, '已移动到第 ' + position + ' 位');
  }
  function moveHandle(item, position, revision) {
    let origin, dragged = false, drop = null;
    const handle = action('第 ' + position + ' 位', () => {
      if (dragged) { dragged = false; return; }
      moving = {item, revision};
      el('move-title').textContent = '移动「' + item.title + '」';
      el('position').max = group.count; el('position').value = position;
      el('move-dialog').showModal(); el('position').select();
    });
    handle.classList.add('move-handle');
    handle.title = '拖动调整顺序，或点击输入位置';
    handle.onpointerdown = e => {
      if (e.button !== 0) return;
      origin = e.clientY; dragged = false; handle.setPointerCapture(e.pointerId);
    };
    handle.onpointermove = e => {
      if (origin == null || Math.abs(e.clientY - origin) < 5 && !dragged) return;
      dragged = true;
      if (e.clientY > innerHeight - 50) window.scrollBy(0, 24);
      else if (e.clientY < 50) window.scrollBy(0, -24);
      drop?.classList.remove('drop-target');
      drop = document.elementFromPoint(e.clientX, e.clientY)?.closest('.shelf-row[data-position]');
      drop?.classList.add('drop-target');
    };
    handle.onpointerup = () => {
      const to = Number(drop?.dataset.position);
      if (dragged && to && to !== position) moveWork(item, to, revision);
      origin = null; drop?.classList.remove('drop-target'); drop = null;
    };
    handle.onpointercancel = () => {
      origin = null; drop?.classList.remove('drop-target'); drop = null;
    };
    return handle;
  }
  async function request(path, options) {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '读取失败');
    return data;
  }
  async function load(message = '') {
    const token = ++sequence;
    el('retry').hidden = true; el('picked').hidden = true; el('pick').disabled = true;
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
        el('shelf-tools').hidden = false; el('visibility').hidden = false;
        el('visibility').textContent = group.hidden ? '恢复分组显示' : '隐藏分组';
        el('pick').hidden = !data.total; el('pick').disabled = false;
        el('arrange').hidden = group.count < 2 || !!el('search').value;
        if (el('arrange').hidden) arranging = false;
        el('arrange').textContent = arranging ? '完成排列' : '排列作品';
        el('arrange').setAttribute('aria-pressed', String(arranging));
        for (const [index, item] of data.entries.entries()) {
          const label = workLabel(item);
          const format = document.createElement('small');
          format.textContent = item.kind === 'manga' ? (item.local ? '漫画 · 本地目录' : '漫画') : '小说';
          const position = data.offset + index + 1;
          const entry = row(label, format, arranging ? moveHandle(item, position, group.revision) :
            action('移出', () => change({op:'remove',id:gid,item}, '已移出分组', item)));
          entry.dataset.position = position;
        }
        el('notice').textContent = message || (data.total ? '共 ' + data.total + ' 部' : (el('search').value ? '没有匹配的作品' : '分组为空，可在作品详情中加入。'));
      } else {
        const identity = new URLSearchParams();
        if (target) {
          for (const key of ['kind','key','source','url']) {
            if (target[key]) identity.set(key, target[key]);
          }
        }
        if (showHidden) identity.set('include_hidden','1');
        const query = '?' + identity;
        const data = await request('/api/shelves' + query);
        if (token !== sequence) return;
        el('rows').replaceChildren();
        el('hidden-groups').hidden = !data.hidden_count && !showHidden;
        el('hidden-groups').textContent = showHidden ? '收起隐藏分组' : '查看隐藏分组';
        el('hidden-groups').setAttribute('aria-pressed', String(showHidden));
        for (const g of data.groups) {
          if (target) {
            const label = document.createElement('span'); label.className = 'label'; label.textContent = g.name;
            const toggle = action(g.contains ? '已加入' : '加入', () => change({op:g.contains ? 'remove' : 'add',id:g.id,item:target},
              g.contains ? '已从「' + g.name + '」移出' : '已加入「' + g.name + '」'));
            toggle.setAttribute('aria-pressed', String(g.contains)); toggle.setAttribute('aria-label', g.name + (g.contains ? '，已加入' : '，加入'));
            row(label, toggle);
          } else {
            const count = document.createElement('small'); count.textContent = (g.hidden ? '已隐藏 · ' : '') + g.count + ' 部';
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
      const result = await request('/api/shelves', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      if (body.op === 'delete') { location.replace('/shelves'); return; }
      undo = removed ? {item:removed, position:result.removed_position} : null; el('undo').hidden = !undo;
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
  el('undo').onclick = () => { if (undo) change({op:'add',id:gid,...undo}, '已放回分组'); };
  el('hidden-groups').onclick = () => { showHidden = !showHidden; load(); };
  el('visibility').onclick = () => {
    if (group) change({op:'visibility',id:gid,hidden:!group.hidden,revision:group.revision},
      group.hidden ? '已恢复分组显示' : '已从分组列表隐藏，可通过“查看隐藏分组”找回');
  };
  el('arrange').onclick = () => { arranging = !arranging; load(); };
  el('cancel-move').onclick = () => el('move-dialog').close();
  el('move-form').onsubmit = e => {
    e.preventDefault(); el('move-dialog').close();
    if (moving) moveWork(moving.item, el('position').valueAsNumber, moving.revision);
    moving = null;
  };
  el('pick').onclick = async () => {
    const token = sequence;
    el('pick').disabled = true;
    try {
      const data = await request('/api/shelves/' + encodeURIComponent(gid) + '/pick?' + new URLSearchParams({q:el('search').value}));
      if (token !== sequence) return;
      const picked = el('picked'); picked.hidden = false;
      picked.replaceChildren(data.entry ? workLabel(data.entry) : document.createTextNode('没有匹配的作品'));
    } catch (error) { if (token === sequence) el('notice').textContent = error.message; }
    finally { if (token === sequence) el('pick').disabled = false; }
  };
  el('search').oninput = () => { page = 1; load(); }; el('prev').onclick = () => { if (page > 1) { page--; load(); } };
  el('next').onclick = () => { if (page < pages) { page++; load(); } }; el('retry').onclick = () => load();
  window.addEventListener('pageshow', e => { if (e.persisted) load(); });
  load();
})();
