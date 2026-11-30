// Publication labels are opaque strings (e.g. "iv", "42", "A-2"). The list is
// only a directory: every use, including Return, verifies a fresh chapter.
function bindPublicationNavigation({key, position, read}) {
  const sidebar = document.querySelector('#publication-entries');
  const dialog = document.querySelector('#publication-dialog');
  const title = dialog.querySelector('h2');
  const input = dialog.querySelector('input');
  const list = dialog.querySelector('ul');
  const status = dialog.querySelector('[role="status"]');
  const earlier = dialog.querySelector('[data-batch="-1"]');
  const later = dialog.querySelector('[data-batch="1"]');
  const retry = document.querySelector('#publication-retry');
  const back = document.querySelector('#publication-back');
  const backStatus = document.querySelector('#publication-back-status');
  const triggers = [...sidebar.querySelectorAll('[data-list]')];
  const history = [];
  const batch = 40;
  let catalog = null, loading = false, generation = 0;
  let kind, filtered, start, origin;
  let intent = 0;

  function valid(item) {
    return item && typeof item.label === 'string' && item.label.trim()
      && typeof item.url === 'string' && item.url && typeof item.revision === 'string' && item.revision
      && Number.isInteger(item.index) && item.index > 0
      && Number.isInteger(item.paragraph) && item.paragraph >= -1;
  }

  async function load() {
    if (catalog || loading) return;
    const ticket = generation;
    loading = true;
    retry.hidden = true;
    try {
      const response = await fetch('/api/books/' + encodeURIComponent(key) + '/publication-navigation',
        {cache:'no-store'});
      if (!response.ok) throw Error('出版物导航读取失败');
      const data = await response.json();
      if (ticket !== generation) return;
      catalog = {pages:data.pages.filter(valid), landmarks:data.landmarks.filter(valid)};
      for (const button of triggers) button.hidden = !catalog[button.dataset.list].length;
    } catch {
      if (ticket === generation) retry.hidden = false;
    } finally {
      if (ticket === generation) loading = false;
    }
  }

  function refresh() {
    ++generation;
    ++intent;
    if (dialog.open) dialog.close();
    backStatus.textContent = '';
    catalog = null;
    loading = false;
    for (const button of triggers) button.hidden = true;
    retry.hidden = true;
    if (matchMedia('(min-width:769px)').matches || sidebar.closest('.reader-side').classList.contains('open')) load();
  }

  function draw() {
    const fragment = document.createDocumentFragment();
    for (const item of filtered.slice(start, start + batch)) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = item.label;
      const context = document.createElement('small');
      context.textContent = '第 ' + item.index + ' 章 · ' +
        (item.paragraph === -1 ? '章标题' : '第 ' + (item.paragraph + 1) + ' 段');
      button.append(context);
      button.onclick = () => jump(item, false);
      const row = document.createElement('li');
      row.append(button);
      fragment.append(row);
    }
    list.replaceChildren(fragment);
    list.scrollTop = 0;
    const end = Math.min(start + batch, filtered.length);
    status.textContent = filtered.length ? (start + 1) + '–' + end + ' / ' + filtered.length : '没有匹配项';
    earlier.hidden = start === 0;
    later.hidden = end === filtered.length;
  }

  function normalized(label) { return label.normalize('NFKC').trim().toLowerCase(); }
  function filter() {
    ++intent;
    const query = normalized(input.value);
    filtered = query ? catalog[kind].filter(item => normalized(item.label).includes(query)) : catalog[kind];
    start = 0;
    draw();
  }

  function open(button) {
    ++intent;
    backStatus.textContent = '';
    origin = position();
    kind = button.dataset.list;
    title.textContent = button.textContent;
    input.value = '';
    input.placeholder = kind === 'pages' ? '输入原页码，如 iv、42、A-2' : '输入名称，如正文、附录';
    input.setAttribute('aria-label', kind === 'pages' ? '查找纸书页码' : '查找书内导航');
    dialog.showModal();
    filter();
    input.focus({preventScroll:true});
  }

  async function jump(target, returning) {
    const ticket = ++intent;
    const active = () => intent === ticket && (returning
      ? !document.querySelector('dialog[open], #m-sheet.open, .reader-side.open')
      : dialog.open);
    const message = returning ? backStatus : status;
    const pending = '正在核对章节…';
    message.textContent = pending;
    try {
      await read(target, active, () => {
        if (!returning) dialog.close();
        const toggle = document.querySelector('#toc-toggle');
        if (toggle.getAttribute('aria-expanded') === 'true') toggle.click();
        if (returning) history.pop();
        else if (origin) history.push(origin);
        back.hidden = !history.length;
        backStatus.textContent = '';
      });
    } catch (error) {
      if (active()) message.textContent = error.message;
    } finally {
      if (ticket === intent && message.textContent === pending) message.textContent = '';
    }
  }

  for (const button of triggers) button.onclick = () => open(button);
  retry.onclick = load;
  input.oninput = filter;
  dialog.querySelector('form').onsubmit = event => {
    event.preventDefault();
    const query = normalized(input.value);
    const exact = filtered.filter(item => normalized(item.label) === query);
    if (query && exact.length === 1) jump(exact[0], false);
    else if (filtered.length) list.querySelector('button').focus();
  };
  earlier.onclick = () => { ++intent; start -= batch; draw(); list.querySelector('button').focus(); };
  later.onclick = () => { ++intent; start += batch; draw(); list.querySelector('button').focus(); };
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  back.onclick = () => jump(history[history.length - 1], true);
  return {refresh, load};
}
