(() => {
  const el = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const connection = params.get('connection'), library = params.get('library');
  const connectionName = params.get('account_name') || '家庭书库';
  const libraryName = params.get('library_name') || '系列';
  const series = params.get('series');
  const pageKey = series ? 'progress_page' : 'page';
  const page = Number(params.get(pageKey) || 1);
  const api = '/api/home-libraries';
  function view(values) {
    const query = new URLSearchParams(values).toString();
    return '/home-libraries' + (query ? '?' + query : '');
  }
  const atAccount = id => ({connection:id, account_name:connectionName});
  function link(text, href) {
    const a = document.createElement('a');
    a.textContent = text; a.href = href;
    return a;
  }
  async function request(url, options) {
    const res = await fetch(url, {cache:'no-store', ...options});
    const result = await res.json().catch(() => ({}));
    if (!res.ok) throw Error(result.error || '无法读取家庭书库。');
    return result;
  }
  function row(title, href, note) {
    const li = document.createElement('li');
    li.append(link(title, href));
    if (note) {
      const small = document.createElement('small');
      small.textContent = note;
      li.append(small);
    }
    return li;
  }
  function accountRow(account) {
    const li = row(account.name, view({connection:account.id, account_name:account.name}), account.account);
    const tools = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = '管理连接';
    const edit = document.createElement('button');
    edit.type = 'button'; edit.className = 'btn'; edit.textContent = '更新密钥';
    edit.onclick = () => {
      el('connect').open = true;
      el('server-name').value = account.name;
      el('server-url').value = account.url;
      el('api-key').value = '';
      el('api-key').focus();
    };
    const forget = document.createElement('button');
    forget.type = 'button'; forget.className = 'btn'; forget.textContent = '移除连接';
    forget.onclick = async () => {
      if (!confirm('移除「' + account.name + '」的连接？本机已下载的文件会保留。')) return;
      forget.disabled = true;
      try {
        await request(api + '/connections/' + encodeURIComponent(account.id), {method:'DELETE'});
        await load();
        el('connect').querySelector('summary').focus();
      } catch (err) { el('status').textContent = err.message; }
      finally { forget.disabled = false; }
    };
    tools.append(summary, edit, forget); li.append(tools);
    return li;
  }
  function paging(pages) {
    const nav = el('pages');
    nav.replaceChildren();
    nav.hidden = pages <= 1 && page === 1;
    if (nav.hidden) return;
    const pageLink = (label, n) => {
      const query = new URLSearchParams(params);
      query.set(pageKey, String(n));
      nav.append(link(label, view(query)));
    };
    if (page > 1) pageLink('上一页', Math.min(page - 1, Math.max(1, pages)));
    nav.append(document.createTextNode('第 ' + page + ' 页'));
    if (page < pages) pageLink('下一页', page + 1);
  }
  function showPending(count) {
    el('sync').hidden = !count;
    el('pending').textContent = count ? count + ' 册有本机阅读进度待同步。' : '';
  }
  el('sync-now').onclick = async () => {
    el('sync-now').disabled = true;
    try {
      const result = await request(api + '/' + encodeURIComponent(connection) + '/sync-progress', {method:'POST'});
      el('sync-status').textContent = '';
      if (series) await load();
      showPending(result.pending_progress);
      el('status').textContent = result.pending_progress ? '正在同步，可稍后刷新。' : '本机阅读进度已同步。';
    } catch (err) { el('sync-status').textContent = err.message; }
    finally { el('sync-now').disabled = false; }
  };
  async function load() {
    el('items').replaceChildren();
    el('retry').hidden = true; el('pages').hidden = true;
    el('status').textContent = '正在读取…';
    try {
      let rows, empty;
      if (!connection) {
        el('connect').hidden = false;
        const {items} = await request(api + '/connections');
        rows = items.map(accountRow);
        empty = '还没有连接家庭书库。';
      } else if (!library) {
        el('heading').textContent = connectionName;
        el('parent').href = view({}); el('parent').textContent = '← 家庭书库';
        const {items, pending_progress} = await request(api + '/' + encodeURIComponent(connection) + '/libraries');
        showPending(pending_progress);
        rows = items.map(item => row(item.title, view({...atAccount(connection), library:item.id, library_name:item.title})));
        empty = '这个账号当前没有可访问的书库。';
      } else if (series) {
        const title = params.get('series_name') || '系列';
        el('heading').textContent = title + ' · 服务器阅读进度';
        const parent = new URLSearchParams(params);
        ['series', 'series_name', 'progress_page'].forEach(key => parent.delete(key));
        el('parent').href = view(parent); el('parent').textContent = '← ' + libraryName;
        const data = await request(api + '/' + encodeURIComponent(connection) + '/series/' +
          encodeURIComponent(series) + '/progress?page=' + encodeURIComponent(page));
        showPending(data.pending_progress);
        rows = data.items.map(item => row(item.title, '/manga_reader?' + new URLSearchParams({
          source:'komga', cid:connection + '~' + series, chapter_id:item.book, pg:item.page, title
        }), (item.completed ? '已读完 · ' : '') + '第 ' + item.page + ' / ' + item.total + ' 页'));
        paging(data.pages);
        empty = '这个账号在此系列还没有服务器阅读记录。';
      } else {
        el('heading').textContent = libraryName;
        el('parent').href = view(atAccount(connection)); el('parent').textContent = '← ' + connectionName;
        el('filter').hidden = false;
        el('term').value = params.get('q') || '';
        const query = new URLSearchParams({page:String(page), q:el('term').value});
        const {items, pages} = await request(api + '/' + encodeURIComponent(connection) +
          '/libraries/' + encodeURIComponent(library) + '/series?' + query);
        rows = items.map(item => {
          const li = row(item.title, '/manga_detail?' +
            new URLSearchParams({source:'komga', id:item.comic_id, title:item.title}),
            Number.isInteger(item.books) ? item.books + ' 册' : '');
          const query = new URLSearchParams(params);
          query.set('series', item.id); query.set('series_name', item.title);
          li.append(link('服务器阅读进度', view(query)));
          return li;
        });
        paging(pages);
        empty = el('term').value ? '此书库中没有匹配的系列。' : '此页没有系列。';
      }
      document.title = el('heading').textContent;
      el('items').replaceChildren(...rows);
      el('status').textContent = rows.length ? '' : empty;
    } catch (err) {
      el('status').textContent = err.message;
      el('retry').hidden = false;
    }
  }
  el('filter').onsubmit = event => {
    event.preventDefault();
    const query = new URLSearchParams(params);
    query.delete('page');
    if (el('term').value.trim()) query.set('q', el('term').value.trim()); else query.delete('q');
    location.assign(view(query));
  };
  el('connection-form').onsubmit = async event => {
    event.preventDefault();
    const submit = event.currentTarget.querySelector('button');
    submit.disabled = true;
    el('connect-status').textContent = '正在验证账号…';
    try {
      const {item} = await request(api + '/connections', {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({
          name:el('server-name').value, base_url:el('server-url').value, api_key:el('api-key').value})});
      el('api-key').value = '';
      location.assign(view({connection:item.id, account_name:item.name}));
    } catch (err) {
      el('connect-status').textContent = err.message;
    } finally { submit.disabled = false; }
  };
  el('retry').onclick = load;
  load();
})();
