(() => {
  const el = id => document.getElementById('map-' + id);
  const node = (tag, text) => {
    const result = document.createElement(tag);
    if (text != null) result.textContent = text;
    return result;
  };
  const key = document.querySelector('.mind-map').dataset.key;
  const base = '/api/books/' + encodeURIComponent(key) + '/mind-map';
  const parent = document.querySelector('[data-reader-parent]');
  readerChildParent.set(parent.href, parent.textContent, url => {
    if (url.pathname === '/novel_detail' && url.searchParams.get('key') === key) return '返回作品';
    if (url.pathname === '/books/' + encodeURIComponent(key) + '/notes/export') return '返回划线笔记';
    if (url.pathname === '/reader/' + encodeURIComponent(key)) return '返回阅读器';
    return '';
  });
  const selected = new Map(), passages = new Map();
  const expanded = {chapters:new Set(), topics:new Set()};
  let catalog, edition, page = 1, query = '', graph, view = 'chapters';
  let loading = false, building = false, catalogSeq = 0, buildSeq = 0, jumpSeq = 0, frame;
  const status = message => { el('status').textContent = message; };
  const keywords = () => [...new Set(el('keywords').value.split(/[\n,，]/).map(s => s.trim()).filter(Boolean))];

  function refreshSelection() {
    el('selection').textContent = '已选 ' + selected.size + ' / 24 章';
    el('build').disabled = !selected.size || !edition || loading || building;
    for (const input of el('catalog').querySelectorAll('input')) {
      input.checked = selected.has(input.value);
      input.disabled = !input.checked && selected.size >= 24;
    }
    const rows = el('chosen').querySelector('ul');
    rows.replaceChildren();
    if (!selected.size) rows.append(node('li', '尚未选择章节'));
    for (const row of selected.values()) {
      const item = node('li', row.title), remove = node('button', '移除');
      remove.className = 'btn small'; remove.setAttribute('aria-label', '移除' + row.title);
      remove.onclick = () => {
        selected.delete(row.url); changed();
        (rows.querySelector('button') || el('chosen').querySelector('summary')).focus();
      };
      item.append(remove); rows.append(item);
    }
  }
  function changed() {
    ++buildSeq; ++jumpSeq; building = false;
    if (graph) status('选择已变化。重新生成可更新下方导图。');
    else status('');
    refreshSelection();
  }
  function drawCatalog() {
    el('catalog').replaceChildren();
    for (const row of catalog.items) {
      const label = node('label'), input = node('input');
      input.type = 'checkbox'; input.value = row.url;
      label.append(input, node('span', row.index + ' · ' + row.title));
      input.onchange = () => {
        if (input.checked && selected.size < 24) selected.set(row.url, row);
        else selected.delete(row.url);
        changed();
      };
      el('catalog').append(label);
    }
    if (!catalog.items.length) el('catalog').append(node('p', '没有匹配的章节。'));
    el('catalog').scrollTop = 0;
    el('prev').disabled = page <= 1; el('next').disabled = page >= catalog.pages;
    el('page').textContent = catalog.total ? '第 ' + page + ' / ' + catalog.pages + ' 页' : '共 0 章';
    refreshSelection();
  }
  async function loadCatalog(wanted, term) {
    const ticket = ++catalogSeq;
    loading = true; page = wanted; query = term;
    el('catalog').replaceChildren(); el('page').textContent = '正在读取…';
    el('prev').disabled = el('next').disabled = true; el('retry').hidden = true;
    refreshSelection();
    try {
      const data = await requestJSON(base + '/chapters?' + new URLSearchParams({page:wanted, q:term}), {cache:'no-store'});
      if (ticket !== catalogSeq) return;
      if (edition && edition !== data.edition) {
        ++jumpSeq; ++buildSeq; building = false;
        selected.clear(); graph = null; el('result').hidden = true;
        status('作品版本已变化，请重新选择章节。');
      }
      edition = data.edition; catalog = data; page = data.page;
      setTitle(data.title); drawCatalog();
    } catch (error) {
      if (ticket !== catalogSeq) return;
      catalog = null; el('page').textContent = error.message; el('retry').hidden = false;
    } finally {
      if (ticket === catalogSeq) { loading = false; refreshSelection(); }
    }
  }
  function setTitle(title) { document.title = title + ' · 读书思维导图'; }
  el('search').onsubmit = event => { event.preventDefault(); loadCatalog(1, el('query').value.trim()); };
  el('prev').onclick = () => loadCatalog(page - 1, query);
  el('next').onclick = () => loadCatalog(page + 1, query);
  el('retry').onclick = () => loadCatalog(page, query);
  el('keywords').oninput = changed;

  function drawLines() {
    const container = el('graph'), svg = container.querySelector('svg');
    if (el('result').hidden) return;
    const box = container.getBoundingClientRect(), narrow = matchMedia('(max-width:760px)').matches;
    const paths = document.createDocumentFragment();
    function connect(parent, child) {
      const a = parent.getBoundingClientRect(), b = child.getBoundingClientRect();
      const x = (narrow ? a.left + 9 : a.right) - box.left;
      const y = (narrow ? a.bottom : a.top + a.height / 2) - box.top;
      const endX = b.left - box.left, endY = b.top + b.height / 2 - box.top;
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      const midX = (x + endX) / 2;
      path.setAttribute('d', narrow ? 'M' + x + ' ' + y + 'V' + endY + 'H' + endX :
        'M' + x + ' ' + y + 'C' + midX + ' ' + y + ' ' + midX + ' ' + endY + ' ' + endX + ' ' + endY);
      paths.append(path);
    }
    for (const group of el('branches').children) {
      const branch = group.firstElementChild, leaves = group.lastElementChild;
      connect(el('root'), branch);
      if (!leaves.hidden) for (const leaf of leaves.children) connect(branch, leaf.firstElementChild);
    }
    svg.replaceChildren(paths);
  }
  function redraw() { cancelAnimationFrame(frame); frame = requestAnimationFrame(drawLines); }
  new ResizeObserver(redraw).observe(el('graph'));
  function groups() {
    if (view === 'chapters') return graph.chapters.map(ch => ({
      key:ch.url, label:ch.title, items:ch.passages, detail:ch.passages.length + ' 处原文'
    }));
    return graph.topics.map(topic => {
      const items = topic.passages.map(id => passages.get(id)).filter(Boolean);
      const count = new Set(items.map(item => item.anchor.url)).size;
      return {key:topic.label, label:topic.label, items, detail:count + ' 章 · ' + items.length + ' 处原文'};
    });
  }
  function remember(focusId) {
    const snapshot = {edition, catalog, page, query, graph, view, selected:[...selected], draft:el('query').value,
      keywords:el('keywords').value, settings:el('settings').open, chosen:el('chosen').open, focusId,
      chapters:[...expanded.chapters], topics:[...expanded.topics]};
    history.replaceState({...history.state, mindMap:snapshot}, '');
  }
  async function openPassage(item, button) {
    const ticket = ++jumpSeq;
    button.disabled = true; status('正在核对原文…');
    try {
      if (!item.anchor || item.anchor.map_edition !== graph.edition) throw Error('版本不匹配，请重新生成导图。');
      await mindMapLocation.resolve(key, item.anchor);
      if (ticket !== jumpSeq) return;
      remember(button.id);
      status(''); mindMapLocation.open(key, item.anchor);
    } catch (error) {
      if (ticket === jumpSeq) {
        status(error.status === 409 ? '原文或版本已变化，请重新生成导图。' : error.message);
        el('status').scrollIntoView({block:'nearest'});
      }
    } finally { button.disabled = false; }
  }
  function renderGraph() {
    ++jumpSeq;
    const branches = el('branches');
    branches.replaceChildren(); passages.clear();
    for (const chapter of graph.chapters) for (const item of chapter.passages) passages.set(item.id, item);
    el('result').hidden = false; el('title').textContent = '关系图'; el('root').textContent = graph.title;
    for (const button of document.querySelectorAll('[data-view]'))
      button.setAttribute('aria-pressed', String(button.dataset.view === view));
    branches.setAttribute('aria-label', graph.title + (view === 'chapters' ? '的章节关系' : '的主题关联'));
    const branchesData = groups();
    el('summary').textContent = view === 'chapters' ?
      graph.chapters.length + ' 章 · ' + passages.size + ' 处原文' :
      (branchesData.length ? branchesData.length + ' 个主题' : '没有主题关联。可在选章区添加关键词后重新生成。');
    branchesData.forEach((group, i) => {
      const li = node('li'), toggle = node('button'), leaves = node('ul');
      li.className = 'map-branch'; toggle.className = 'map-node';
      toggle.append(node('strong', group.label), node('small', group.detail));
      leaves.id = 'map-' + view + '-leaves-' + i; leaves.className = 'map-leaves';
      leaves.setAttribute('aria-label', group.label + '的原文');
      toggle.setAttribute('aria-controls', leaves.id);
      for (const [j, item] of group.items.entries()) {
        const leaf = node('li'), original = node('button', item.label);
        original.className = 'map-node'; original.id = 'map-' + view + '-' + i + '-' + j;
        const source = view === 'topics' ? item.anchor.title : item.topics.join(' · ');
        original.append(node('small', [source, '阅读原文'].filter(Boolean).join(' · ')));
        original.onclick = () => openPassage(item, original);
        leaf.append(original); leaves.append(leaf);
      }
      const show = () => {
        const open = expanded[view].has(group.key);
        leaves.hidden = !open; toggle.setAttribute('aria-expanded', String(open)); redraw();
      };
      toggle.onclick = () => {
        if (expanded[view].has(group.key)) expanded[view].delete(group.key);
        else expanded[view].add(group.key);
        show();
      };
      show(); li.append(toggle, leaves); branches.append(li);
    });
    const unavailable = el('unavailable');
    unavailable.hidden = !graph.unavailable.length;
    const missing = unavailable.querySelector('ul');
    missing.replaceChildren(...graph.unavailable.map(ch => node('li', (ch.title || selected.get(ch.url)?.title || '已移除的章节') + ' · ' + ch.reason)));
    redraw();
  }
  for (const button of document.querySelectorAll('[data-view]')) button.onclick = () => {
    view = button.dataset.view; renderGraph();
  };
  el('build').onclick = async () => {
    const topics = keywords();
    if (topics.length > 8) { status('最多填写 8 个不同的关键词。'); el('keywords').focus(); return; }
    const ticket = ++buildSeq; ++jumpSeq; building = true; refreshSelection();
    status('正在生成导图…');
    try {
      const data = await requestJSON(base, {method:'POST', body:{edition, chapters:[...selected.keys()], topics}});
      if (ticket !== buildSeq) return;
      if (data.edition !== edition) throw Error('版本已变化，请重新读取目录。');
      graph = data; view = 'chapters'; expanded.chapters.clear(); expanded.topics.clear();
      if (data.chapters[0]) expanded.chapters.add(data.chapters[0].url);
      if (data.topics[0]) expanded.topics.add(data.topics[0].label);
      renderGraph(); el('settings').open = false; status('');
      el('title').focus();
    } catch (error) {
      if (ticket === buildSeq) {
        status(error.message);
        if (error.status === 409) loadCatalog(page, query);
      }
    } finally {
      if (ticket === buildSeq) { building = false; refreshSelection(); }
    }
  };

  const previous = history.state?.mindMap;
  if (previous) {
    ({edition, catalog, graph, page, query, view} = previous);
    el('settings').open = previous.settings; el('chosen').open = previous.chosen;
    el('query').value = previous.draft; el('keywords').value = previous.keywords;
    for (const [url, row] of previous.selected) selected.set(url, row);
    for (const mode of ['chapters', 'topics']) for (const id of previous[mode]) expanded[mode].add(id);
    if (catalog) { setTitle(catalog.title); drawCatalog(); } else loadCatalog(page, query);
    if (graph) {
      renderGraph();
      document.getElementById(previous.focusId)?.focus({preventScroll:true});
    }
  } else loadCatalog(1, '');
})();
