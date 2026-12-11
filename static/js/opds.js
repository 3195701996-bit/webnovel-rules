(() => {
  const byId = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const address = params.get('url');
  const term = params.get('query') || '';
  const connection = params.get('connection');
  const revision = Number(params.get('revision'));
  const languageNames = typeof Intl.DisplayNames === 'function'
    ? new Intl.DisplayNames(['zh-CN'], {type:'language'}) : null;
  function languageName(tag) {
    try { return languageNames?.of(tag) || tag; }
    catch (_) { return tag; }
  }
  function target(url, query) {
    const q = new URLSearchParams({url});
    if (connection) { q.set('connection', connection); q.set('revision', revision); }
    if (query) q.set('query', query);
    return '/opds?' + q;
  }
  function link(text, url) {
    const a = document.createElement('a');
    a.className = 'btn'; a.href = url; a.textContent = text;
    return a;
  }
  async function api(path, values) {
    if (values && connection) values = {...values, connection, revision};
    const options = values ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(values)} : {};
    const response = await fetch('/api/opds/' + path, options);
    const data = await response.json();
    if (!response.ok) throw Error(data.error || '书目暂时不可用');
    return data;
  }
  function renderBook(book) {
    const row = document.createElement('article');
    const name = document.createElement('strong');
    name.textContent = book.title; row.append(name);
    const metadata = [book.author, (book.languages || []).map(languageName).join('、')].filter(Boolean);
    if (metadata.length) {
      const line = document.createElement('p'); line.textContent = metadata.join(' · '); row.append(line);
    }
    if (book.description) {
      const details = document.createElement('details');
      const summary = document.createElement('summary'); summary.textContent = '作品简介';
      const text = document.createElement('p'); text.className = 'synopsis'; text.textContent = book.description;
      details.append(summary, text); row.append(details);
    }
    if (!book.files.length) {
      const unavailable = document.createElement('small');
      unavailable.textContent = '此项暂无可直接导入的版本'; row.append(unavailable);
    }
    const choices = document.createElement('div'); choices.className = 'actions'; row.append(choices);
    const status = document.createElement('span'); status.setAttribute('role','status'); row.append(status);
    for (const file of book.files) {
      if (file.format === 'iiif') {
        choices.append(link('打开扫描册', '/iiif?' + new URLSearchParams({manifest:file.url})));
        continue;
      }
      const button = document.createElement('button'); button.className = 'btn';
      const streaming = file.format === 'pse';
      button.textContent = streaming ? '逐页阅读 · ' + file.count + ' 页' : (file.sample ? '下载试读 · ' : '加入书架 · ') + [file.title, file.size_label].filter(Boolean).join(' · ');
      button.onclick = async () => {
        const buttons = [...choices.querySelectorAll('button')];
        buttons.forEach(b => b.disabled = true);
        status.textContent = streaming ? '正在打开漫画…' : '正在下载并导入…';
        try {
          if (streaming) {
            const data = await api('stream', {...file, title:book.title});
            location.assign('/iiif?' + new URLSearchParams({book:data.key}));
            return;
          }
          const data = await api('import', {url:file.url, format:file.format, title:book.title});
          const dest = data.source ? '/manga_detail?' + new URLSearchParams({source:data.source,id:data.key,catalog:'local'})
            : '/novel_detail?key=' + encodeURIComponent(data.key);
          status.replaceChildren(data.created ? '已加入书架。 ' : '已在书架中。 ', link('打开作品', dest));
        } catch (err) { status.textContent = err.message; }
        finally { buttons.forEach(b => b.disabled = false); }
      };
      choices.append(button);
    }
    return row;
  }
  async function load() {
    byId('retry').hidden = true;
    try {
      if (!address && !connection) {
        byId('home').hidden = false;
        const input = byId('address').elements.url;
        try { input.value = localStorage.getItem('opds.custom') || ''; } catch (_) {}
        byId('address').onsubmit = e => {
          e.preventDefault();
          try { sessionStorage.setItem('opds.pending', input.value); } catch (_) {}
          location.assign(target(input.value));
        };
        const data = await api('catalogs');
        byId('presets').replaceChildren(...data.catalogs.map(c => link(c.title,target(c.url))));
        byId('status').textContent = '';
        await window.PrivateOpdsConnections.load();
        return;
      }
      byId('back').textContent = '← 返回书目'; byId('back').href = '/opds';
      if (document.referrer.startsWith(location.origin + '/opds')) {
        byId('back').onclick = e => { e.preventDefault(); history.back(); };
      }
      byId('status').textContent = '正在读取书目…';
      const feed = await api('browse', {url:address, query:term});
      try {
        if (!connection && sessionStorage.getItem('opds.pending') === address && !term) {
          localStorage.setItem('opds.custom', address); sessionStorage.removeItem('opds.pending');
        }
      } catch (_) {}
      byId('title').textContent = feed.title;
      const search = byId('search'); search.hidden = !feed.search;
      search.elements.query.value = term;
      search.onsubmit = e => { e.preventDefault(); location.assign(target(feed.search,search.elements.query.value.trim())); };
      const filters = byId('facets');
      filters.hidden = !feed.facets.length;
      const options = document.createDocumentFragment();
      for (const group of feed.facets) {
        const heading = document.createElement('h2'); heading.textContent = group.title; options.append(heading);
        const row = document.createElement('div'); row.className = 'actions';
        for (const choice of group.choices) {
          const control = link(choice.title, target(choice.url));
          if (choice.active) { control.classList.add('primary'); control.setAttribute('aria-current','true'); }
          row.append(control);
        }
        options.append(row);
      }
      filters.querySelector('div').replaceChildren(options);
      const content = document.createDocumentFragment(); let count = 0;
      for (const section of feed.sections) {
        if (!section.navigation.length && !section.books.length) continue;
        if (section.title) {
          const h = document.createElement('h2'); h.textContent = section.title; content.append(h);
        }
        const nav = document.createElement('div'); nav.className = 'actions';
        for (const item of section.navigation) nav.append(link(item.title,target(item.url)));
        content.append(nav);
        for (const book of section.books) content.append(renderBook(book));
        count += section.navigation.length + section.books.length;
      }
      byId('results').replaceChildren(content);
      byId('pages').replaceChildren(...feed.pages.map(p => link(p.title,target(p.url))));
      byId('status').textContent = count ? '' : (term ? '未找到匹配的作品' : '书目当前为空');
    } catch (err) {
      byId('status').textContent = err.message; byId('retry').hidden = false;
    }
  }
  byId('retry').onclick = load;
  load();
})();
