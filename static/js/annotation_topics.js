(() => {
  const byId = id => document.getElementById(id);
  const results = byId('excerpts'), summary = byId('summary');
  let generation = 0, jump = 0;
  function params() { return new URLSearchParams(location.search); }
  function choose(tag, page = 1) {
    const query = new URLSearchParams();
    if (tag) query.set('tag', tag);
    if (page > 1) query.set('page', page);
    history.pushState(null, '', location.pathname + (query.size ? '?' + query : ''));
    load();
  }
  function facet(name, count, selected, tag) {
    const b = document.createElement('button');
    b.className = 'btn small';
    b.type = 'button';
    b.setAttribute('aria-pressed', String(selected));
    b.textContent = count == null ? name : name + ' · ' + count;
    b.onclick = () => choose(tag);
    return b;
  }
  function card(item, version) {
    const li = document.createElement('li');
    li.dataset.id = item.id;
    li.dataset.book = item.book_key;
    const title = document.createElement('strong');
    title.textContent = item.book_title + ' · ' + item.title;
    const quote = document.createElement('blockquote');
    quote.textContent = item.quote;
    li.append(title, quote);
    if (item.note) {
      const note = document.createElement('p'); note.className = 'personal-note';
      note.textContent = item.note; li.append(note);
    }
    li.append(annotationTags(item.book_key, item, () => version === generation && load(item), 'known-topics'));
    const open = document.createElement('button');
    open.type = 'button'; open.className = 'btn small'; open.textContent = '回到原文';
    open.onclick = async () => {
      const intent = ++jump;
      open.disabled = true;
      try {
        const url = '/api/books/' + encodeURIComponent(item.book_key) + '/annotations/' + encodeURIComponent(item.id);
        const response = await fetch(url + '/resolve', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
        const data = await response.json();
        if (!response.ok || !data.ok) throw Error(data.error || '无法核对原文。');
        if (version === generation && intent === jump) location.assign('/reader/' + encodeURIComponent(item.book_key) +
          '?annotation=' + encodeURIComponent(item.id));
      } catch (e) { if (version === generation && intent === jump) summary.textContent = e.message; }
      finally { open.disabled = false; }
    };
    li.append(open);
    return li;
  }
  async function load(edited) {
    const version = ++generation, query = params(), tag = query.get('tag');
    summary.textContent = '正在读取摘录…';
    try {
      const response = await fetch('/api/annotations/topics?' + query, {cache:'no-store'});
      const data = await response.json();
      if (version !== generation) return;
      if (!response.ok || !data.ok) throw Error(data.error || '无法读取摘录。');
      if (data.page > Math.max(1, data.pages)) {
        query.set('page', String(Math.max(1, data.pages)));
        history.replaceState(null, '', '?' + query);
        return load(edited);
      }
      byId('topics').replaceChildren(facet('全部摘录', null, !tag, null),
        ...data.topics.map(t => facet(t.tag, t.count, t.tag === data.active_tag, t.tag)));
      byId('known-topics').replaceChildren(...data.topics.map(t => new Option(t.tag)));
      byId('result-title').textContent = data.active_tag || '全部摘录';
      results.replaceChildren(...data.items.map(item => card(item, version)));
      byId('pages').hidden = data.pages < 2;
      byId('page-number').textContent = data.page + ' / ' + data.pages;
      byId('previous').disabled = data.page <= 1;
      byId('next').disabled = data.page >= data.pages;
      byId('previous').onclick = () => choose(tag, data.page - 1);
      byId('next').onclick = () => choose(tag, data.page + 1);
      const message = data.total ? '共 ' + data.total + ' 条摘录。' :
        tag ? '这个主题下没有摘录。' : '还没有摘录。可在小说阅读器选中原文，保存划线笔记。';
      summary.textContent = (edited ? '标签已保存。' : '') + message;
      if (edited) {
        const row = Array.from(results.children).find(r => r.dataset.id === edited.id && r.dataset.book === edited.book_key);
        if (row) {
          row.querySelector('details').open = true;
          row.querySelector('input').focus({preventScroll:true});
        } else byId('topics').querySelector('button').focus({preventScroll:true});
      }
    } catch (e) {
      if (version === generation) {
        results.replaceChildren(); byId('pages').hidden = true;
        summary.textContent = e.message;
      }
    }
  }
  byId('refresh').onclick = () => load();
  window.addEventListener('popstate', () => load());
  window.addEventListener('pageshow', e => { if (e.persisted) load(); });
  load();
})();
