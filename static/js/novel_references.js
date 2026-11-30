// Reader layout measures UTF-16 offsets. The reference API counts Unicode code points.
function referenceCharacter(line, offset = 0) {
  if (offset > 0 && /[\uDC00-\uDFFF]/.test(line.charAt(offset))) offset--;
  return Array.from(line.slice(0, offset)).length + 1;
}

async function readReferenceCandidate(anchor, post, active, read) {
  const stale = '候选位置已变化，请点击「打开段落引用」刷新候选。';
  let result;
  try {
    result = await post('/locations/resolve', {anchor, read:true});
  } catch (error) {
    if (error.status === 409 || error.status === 400 || error.status === 404) throw Error(stale);
    throw error;
  }
  if (!active()) return;
  // The bookmark resolver can relocate an excerpt. Here the user chose a
  // specific occurrence. A changed ordinal is fine only with the same identity.
  const resolved = result.items?.[0];
  if (!resolved || result.count !== 1 || result.items.length !== 1 || result.chapter?.url !== anchor.url ||
      result.chapter.revision !== anchor.revision ||
      !['url', 'revision', 'paragraph', 'start', 'quote'].every(key => resolved[key] === anchor[key])) {
    throw Error(stale);
  }
  await read(result.chapter, anchor, active, stale);
}

function bindNovelReferences({key, source, beginJump, read}) {
  const dialog = document.querySelector('#novel-references');
  const find = selector => dialog.querySelector(selector);
  const createForm = find('#reference-create');
  const openForm = find('#reference-open');
  const picker = find('#reference-paragraph');
  const start = find('#reference-start');
  const output = find('#reference-result');
  const token = output.querySelector('textarea');
  const input = openForm.querySelector('textarea');
  const original = find('#reference-original');
  const confirm = find('#reference-confirm');
  const status = find('[role=status]');
  const rows = find('ul');
  const more = find('[data-more]');
  const base = '/api/books/' + encodeURIComponent(key);
  let chapter, lines = [], search = null, ticket = 0;

  async function post(path, data) {
    const response = await fetch(base + path, {method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      const error = Error(result.error || '操作失败，请重试');
      error.status = response.status;
      error.code = result.code;
      error.quote = result.quote;
      throw error;
    }
    return response.json();
  }

  function showOriginal(quote = '') {
    original.querySelector('blockquote').textContent = quote;
    original.hidden = !quote;
  }
  function clearSearch() {
    ++ticket;
    search = null;
    showOriginal();
    rows.replaceChildren();
    more.hidden = confirm.hidden = true;
    status.textContent = '';
  }
  function clearOutput() {
    output.hidden = true;
    token.value = '';
    find('#reference-quote').textContent = '';
  }
  async function run(fn) {
    const serial = ++ticket;
    const active = () => serial === ticket && dialog.open;
    more.disabled = false;
    try { await fn(active); }
    catch (error) { if (active()) status.textContent = error.message; }
    finally { if (active()) more.disabled = false; }
  }

  function setStart(character) {
    start.max = picker.value ? Array.from(lines[Number(picker.value)]).length : 1;
    start.value = Math.min(character, Number(start.max));
  }
  function openDialog() {
    clearSearch();
    clearOutput();
    input.value = '';
    const snapshot = source();
    chapter = snapshot.chapter;
    lines = chapter?.url && chapter.revision ? readableLines(chapter) : [];
    const options = document.createDocumentFragment();
    const images = new Set([...Object.keys(chapter?.images || {}), ...(chapter?.unavailable_images || [])]);
    const visible = snapshot.position;
    let fallback, selected;
    lines.forEach((line, index) => {
      if (images.has(line)) return;
      const excerpt = Array.from(line.slice(0, 64)).slice(0, 30).join('');
      options.append(new Option('第 ' + (index + 1) + ' 段 · ' + excerpt, String(index)));
      fallback = index;
      if (selected == null && index >= (visible?.paragraph ?? 0)) selected = index;
    });
    selected ??= fallback;
    picker.replaceChildren(options);
    if (selected != null) picker.value = String(selected);
    setStart(selected != null && visible?.paragraph === selected
      ? referenceCharacter(lines[selected], visible.offset) : 1);
    picker.disabled = start.disabled = createForm.querySelector('button').disabled = selected == null;
    if (selected == null) status.textContent = '当前章节没有可引用的正文段落。';
    dialog.showModal();
  }

  picker.onchange = () => { clearSearch(); clearOutput(); setStart(1); };
  start.oninput = () => { clearSearch(); clearOutput(); };
  createForm.onsubmit = event => {
    event.preventDefault();
    clearSearch();
    clearOutput();
    run(async active => {
      const paragraph = Number(picker.value);
      const anchor = {url:chapter.url, revision:chapter.revision, paragraph, start:start.valueAsNumber - 1};
      status.textContent = '正在生成段落引用…';
      const result = await post('/references', {anchor});
      if (!active()) return;
      token.value = result.reference;
      find('#reference-quote').textContent = result.title + ' · 第 ' + (result.paragraph + 1) + ' 段　' + result.quote;
      output.hidden = false;
      try {
        await navigator.clipboard.writeText(result.reference);
        if (active()) status.textContent = '已复制段落引用';
      } catch {
        if (!active()) return;
        token.focus();
        token.select();
        status.textContent = '已选中段落引用，请手动复制。';
      }
    });
  };

  async function openCandidate(anchor, active) {
    const pending = beginJump();
    status.textContent = '正在核对所选段落…';
    await readReferenceCandidate(anchor, post, () => active() && pending(), read);
  }
  function candidateRow(anchor, index) {
    const row = document.createElement('li');
    const title = document.createElement('strong');
    title.id = 'reference-location-' + index;
    title.textContent = anchor.title + ' · 第 ' + (anchor.paragraph + 1) + ' 段 · 第 ' + (anchor.start + 1) + ' 个字符';
    const excerpt = document.createElement('p');
    excerpt.id = title.id + '-excerpt';
    const mark = document.createElement('mark');
    mark.textContent = anchor.quote;
    excerpt.append(anchor.before, mark, anchor.after);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn small';
    button.textContent = '从这里阅读';
    button.setAttribute('aria-describedby', title.id + ' ' + excerpt.id);
    button.onclick = () => run(active => openCandidate(anchor, active));
    row.append(title, excerpt, button);
    return row;
  }

  async function resolvePage(active) {
    const {reference, cursor, confirmed} = search;
    const data = {reference};
    if (cursor) data.cursor = cursor;
    if (confirmed) data.confirm_other_edition = true;
    confirm.hidden = true;
    more.disabled = true;
    status.textContent = '正在查找本地正文…';
    let page;
    try {
      page = await post('/references/resolve', data);
    } catch (error) {
      if (!active()) return;
      if (error.status !== 409 || error.code !== 'other_edition' || confirmed) throw error;
      showOriginal(error.quote);
      status.textContent = error.message;
      confirm.hidden = false;
      find('[data-cancel]').focus();
      return;
    }
    if (!active()) return;
    showOriginal(page.quote);
    if (page.mode === 'exact' && !confirmed && !cursor && page.items.length === 1 && !page.next) {
      await openCandidate(page.items[0], active);
      return;
    }
    if (page.mode !== 'matches') throw Error('引用查找结果无效，请重新打开段落引用。');
    const first = rows.children.length;
    const added = page.items.map((anchor, i) => candidateRow(anchor, first + i));
    rows.append(...added);
    search.cursor = page.next;
    search.missing += page.missing;
    more.hidden = !search.cursor;
    const count = rows.children.length;
    status.textContent = (count ? '已列出 ' + count + ' 个候选位置，请核对上下文后选择。'
      : search.cursor ? '本页没有匹配段落，可继续查找。' : '本书已下载的正文中没有匹配段落。') +
      (search.missing ? ' 有 ' + search.missing + ' 章缺少本地正文。' : '');
    if (added.length) added[0].querySelector('button').focus();
    else if (search.cursor) {
      more.disabled = false;
      more.focus();
    }
  }

  openForm.onsubmit = event => {
    event.preventDefault();
    clearSearch();
    const reference = input.value.trim();
    if (!reference) { status.textContent = '请先粘贴段落引用。'; input.focus(); return; }
    search = {reference, cursor:'', confirmed:false, missing:0};
    run(resolvePage);
  };
  input.oninput = clearSearch;
  more.onclick = () => run(resolvePage);
  find('[data-confirm]').onclick = () => {
    if (confirm.hidden || !search) return;
    search.confirmed = true;
    run(resolvePage);
  };
  find('[data-cancel]').onclick = () => {
    clearSearch();
    status.textContent = '已取消在此版本查找。';
    input.focus();
  };
  find('[data-close]').onclick = () => dialog.close();
  document.querySelector('#references-open').onclick = openDialog;
  dialog.onclose = () => {
    if (dialog.open) return;
    clearSearch();
    clearOutput();
    input.value = '';
    lines = [];
    chapter = null;
    picker.replaceChildren();
  };
  window.addEventListener('pagehide', () => { if (dialog.open) dialog.close(); });
}

if (typeof module !== 'undefined' && module.exports) module.exports = {referenceCharacter, readReferenceCandidate};
