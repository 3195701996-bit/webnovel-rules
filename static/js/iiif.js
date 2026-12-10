(() => {
  const el = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  let book, current = -1, render = 0, moving = false;
  const title = (p, i) => book.format === 'pse' ? p.label : '画布 ' + (i + 1) + ' · ' + (p.label || '未标页码');
  async function api(path, method = 'GET', body) {
    const response = await fetch('/api/iiif/' + path, {method, headers:{'Content-Type':'application/json'},
      body:body && JSON.stringify(body), cache:'no-store'});
    const data = await response.json();
    if (!response.ok) throw Error(data.error || '扫描册暂不可用');
    return data;
  }
  const path = () => 'books/' + book.key;
  const report = err => { el('status').textContent = err.message; };
  function ranges() {
    const spans = [];
    for (let i = 0; i < book.pages.length; i++) {
      if (!book.pages[i].saved) continue;
      const start = i;
      while (book.pages[i + 1]?.saved) i++;
      spans.push(start === i ? String(i + 1) : (start + 1) + '–' + (i + 1));
    }
    el('range').textContent = (book.format === 'pse' ? '已保存页：' : '已保存大图的画布：') + (spans.join('、') || '无');
  }
  function display(i) {
    current = i;
    el('page').value = String(i); el('number').value = String(i + 1); el('retry').disabled = false;
    el('prev').disabled = i <= 0; el('next').disabled = i >= book.pages.length - 1;
    el('zoom').value = '100'; el('retry').hidden = true;
    const page = book.pages[i], generation = ++render;
    const base = '/api/iiif/' + path() + '/pages/' + page.key + '/';
    const viewport = el('viewport');
    viewport.scrollTo(0, 0);
    function load(kind) {
      const image = new Image();
      image.id = 'scan'; image.hidden = true; image.alt = title(page, i);
      viewport.replaceChildren(image);
      el('quality').textContent = '正在读取' + (kind === 'thumbnail' ? '缩略图' : '大图') + '…';
      image.onload = () => {
        if (generation !== render) return;
        el('retry').hidden = kind !== 'thumbnail';
        image.hidden = false; image.style.width = el('zoom').value + '%';
        el('quality').textContent = kind === 'local' ? '正在阅读本机大图' :
          kind === 'full' ? '在线大图 · 尚未离线保存' : '仅缩略图可读 · 大图不可用';
      };
      image.onerror = () => {
        if (generation !== render) return;
        el('retry').hidden = false;
        if (kind !== 'thumbnail' && page.thumbnail) load('thumbnail');
        else el('quality').textContent = book.format === 'pse' && !page.saved
          ? '本页尚未保存，暂时无法从书目取图。' : '本页大图不可用，也没有可读的缩略图';
      };
      image.src = base + kind;
    }
    load(page.saved ? 'local' : page.image || !page.thumbnail ? 'full' : 'thumbnail');
  }
  async function select(i) {
    if (moving || !book.pages[i]) return;
    moving = true; el('page').disabled = true;
    try {
      await api(path() + '/position', 'PUT', {canvas:book.pages[i].id});
      display(i); el('status').textContent = '';
    } catch (err) { report(err); el('page').value = String(current); el('number').value = current < 0 ? '' : String(current + 1); }
    finally { moving = false; el('page').disabled = false; }
  }
  async function open(key) {
    book = await api('books/' + encodeURIComponent(key));
    el('library').hidden = true; el('reader').hidden = false; el('title').textContent = book.title;
    const count = book.pages.length, groupSize = 50;
    const long = count > groupSize;
    el('page').hidden = long && book.format === 'pse';
    if (!el('page').hidden) {
      const options = document.createDocumentFragment();
      book.pages.forEach((p, i) => options.append(new Option(title(p, i), i)));
      el('page').replaceChildren(options);
    }
    el('jump').hidden = !long;
    el('number').max = String(count); el('total').textContent = '/ ' + count + ' 页';
    el('jump').onsubmit = event => { event.preventDefault(); select(el('number').valueAsNumber - 1); };
    const pending = new Set();
    const group = el('group');
    for (let start = 0; start < count; start += groupSize) {
      group.add(new Option('第 ' + (start + 1) + '–' + Math.min(start + groupSize, count) + ' 页', start));
    }
    group.hidden = !long;
    function selectionCount() { el('chosen').textContent = pending.size ? '已选 ' + pending.size + ' 页' : ''; }
    function showChoices() {
      selectionCount();
      const choices = document.createDocumentFragment(), start = Number(group.value);
      for (let i = start; i < Math.min(start + groupSize, count); i++) {
        const p = book.pages[i], label = document.createElement('label'), check = document.createElement('input');
        check.type = 'checkbox'; check.disabled = p.saved; check.checked = p.saved || pending.has(i);
        check.onchange = () => { if (check.checked) pending.add(i); else pending.delete(i); selectionCount(); };
        label.append(check, ' ' + title(p, i)); choices.append(label);
      }
      el('pages').replaceChildren(choices);
    }
    group.onchange = showChoices;
    el('offline').ontoggle = () => {
      if (el('offline').open) {
        group.value = String(Math.floor(Math.max(0, current) / groupSize) * groupSize);
        showChoices();
      }
    };
    ranges();
    el('page').onchange = () => select(Number(el('page').value));
    el('prev').onclick = () => select(current - 1); el('next').onclick = () => select(current + 1);
    el('zoom').onchange = () => { el('scan').style.width = el('zoom').value + '%'; };
    el('retry').onclick = () => display(current);
    el('save').onclick = async () => {
      const checks = [...pending];
      if (!checks.length) { el('status').textContent = '请选择尚未保存的原页'; return; }
      el('save').disabled = true; el('pages').inert = true; group.disabled = true;
      const failed = [];
      for (const [n, i] of checks.entries()) {
        const p = book.pages[i];
        el('status').textContent = '正在保存 ' + (n + 1) + ' / ' + checks.length;
        try {
          await api(path() + '/pages/' + p.key + '/save', 'POST');
          p.saved = true; pending.delete(i);
          if (i === current) display(i);
        } catch (err) { failed.push(title(p, i)); }
      }
      el('save').disabled = false; el('pages').inert = false; group.disabled = false; showChoices(); ranges();
      el('status').textContent = failed.length ? '未取得大图：' + failed.join('、') : '所选大图已保存到本机';
    };
    const i = book.pages.findIndex(p => p.id === book.position);
    if (book.position && i < 0) {
      el('status').textContent = '上次的画布不在当前清单，请选择原页。';
      el('page').selectedIndex = -1; el('prev').disabled = el('next').disabled = el('retry').disabled = true;
      el('page').addEventListener('change', () => { el('retry').disabled = false; }, {once:true});
    } else if (i < 0) await select(0);
    else display(i);
  }
  async function home() {
    const data = await api('books');
    for (const book of data.books) {
      const a = document.createElement('a'); a.textContent = book.title;
      a.href = '/iiif?book=' + book.key; el('saved-list').append(a);
    }
    if (!data.books.length) el('saved-list').textContent = '暂无扫描册';
  }
  el('address').value = params.get('manifest') || '';
  el('open').onsubmit = async e => {
    e.preventDefault(); const button = e.target.querySelector('button'); button.disabled = true;
    try {
      el('status').textContent = '正在读取清单…';
      const data = await api('open', 'POST', {url:el('address').value.trim()});
      location.assign('/iiif?book=' + data.key);
    } catch (err) { report(err); button.disabled = false; }
  };
  (params.has('book') ? open(params.get('book')) : home()).catch(report);
})();
