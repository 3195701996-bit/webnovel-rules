function novelTextPoint(p, offset, preferNext = false) {
  const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    if (offset < node.length || (offset === node.length && !preferNext))
      return [node, offset];
    offset -= node.length;
  }
  return [p, p.childNodes.length];
}

// The API addresses Unicode code points in original paragraphs. DOM Ranges and
// the existing display projector address UTF-16 boundaries in rendered text.
function bindNovelAnnotations({dictionary, key, chapter, lines, projectionAt, beginJump, closeReaderToc, read}) {
  const dialog = document.querySelector('#novel-annotations');
  const chip = document.querySelector('#annotation-selection');
  const toolbar = chip.parentElement;
  const opener = document.querySelector('#annotations-open');
  const field = selector => dialog.querySelector(selector);
  const list = field('[data-list]'), scope = field('[data-scope]'), rows = field('ol');
  const form = field('form'), status = field('[role=status]'), heading = field('h2');
  const colors = {yellow:'黄色', green:'绿色', blue:'蓝色', rose:'玫红色'};
  const base = '/api/books/' + encodeURIComponent(key) + '/annotations';
  const stale = '原文位置已发生变化，请核对笔记。';
  const resolved = new Map(); // Only positions the service has verified, keyed by annotation ID.
  let visibleItems = [], snapshot = null, pressed = null, draft = null;
  let paintFrame = 0, selectionFrame = 0, chapterRequest = 0, operation = 0, writing = false;
  // A local chapter supplies the full original-text SHA-256 required by annotation creation.
  const confirmed = ch => Boolean(ch?.url && /^[0-9a-f]{64}$/.test(ch.revision));
  const paperBody = () => document.querySelector('#paper .body');
  const paragraphPath = url => '?chapter_url=' + encodeURIComponent(url);

  async function request(path, method = 'GET', body) {
    const response = await fetch(base + path, {method, cache:'no-store',
      headers:body ? {'Content-Type':'application/json'} : {}, body:body && JSON.stringify(body)});
    const result = await response.json().catch(() => ({}));
    if (!response.ok || result.ok !== true) throw Error(result.error ||
      (response.status === 409 ? stale : '笔记操作失败，请重试。'));
    return result;
  }

  function rawRange(ch, raw, start, end) {
    if (!ch || ![start, end].every(p => p && Number.isSafeInteger(p.paragraph) &&
        p.paragraph >= 0 && p.paragraph < raw.length && Number.isSafeInteger(p.offset) && p.offset >= 0) ||
        end.paragraph < start.paragraph) return null;
    const sections = raw.slice(start.paragraph, end.paragraph + 1);
    if (sections.some(s => Object.hasOwn(ch.images || {}, s) || ch.unavailable_images?.includes(s))) return null;
    const first = Array.from(sections[0]), last = sections.length === 1 ? first : Array.from(sections.at(-1));
    if (start.offset > first.length || end.offset > last.length ||
        (sections.length === 1 && start.offset >= end.offset)) return null;
    const left = first.slice(0, start.offset).join('').length, right = last.slice(0, end.offset).join('').length;
    sections[sections.length - 1] = sections.at(-1).slice(0, right);
    sections[0] = sections[0].slice(left);
    return {quote:sections.join('\n'), left, right};
  }

  function sourcePoint(node, offset, end, body) {
    let p = node.nodeType === Node.TEXT_NODE ? node.parentElement : node;
    if (p === body) {
      p = body.children[end ? offset - 1 : offset];
      if (!p) return null;
      node = p;
      offset = end ? p.childNodes.length : 0;
    }
    p = p.closest?.('p');
    if (!p || p.parentNode !== body || p.querySelector('img')) return null;
    const paragraph = Array.prototype.indexOf.call(body.children, p);
    const range = document.createRange();
    range.selectNodeContents(p);
    range.setEnd(node, offset);
    const shown = range.toString().length;
    const projection = projectionAt(paragraph);
    const raw = projection.sourceOffset(shown, end);
    // Partial selection of a longer display alias has no exact source boundary.
    if (projection.displayOffset(raw, end) !== shown) return null;
    return {paragraph, offset:Array.from(projection.raw.slice(0, raw)).length};
  }

  function selection() {
    const sel = window.getSelection(), body = paperBody(), ch = chapter();
    if (!confirmed(ch) || !body || !sel || sel.isCollapsed || sel.rangeCount !== 1) return null;
    const range = sel.getRangeAt(0);
    if (!body.contains(range.startContainer) || !body.contains(range.endContainer)) return null;
    const start = sourcePoint(range.startContainer, range.startOffset, false, body);
    const end = sourcePoint(range.endContainer, range.endOffset, true, body);
    const anchor = {url:ch.url, chapter_revision:ch.revision};
    if (!start || !end) return {...anchor, problem:'请完整选取正文文字。显示名的一部分无法对应原文。'};
    const match = rawRange(ch, lines(), start, end);
    if (!match) return {...anchor, problem:'请选择连续的正文文字，选区不能包含插图。'};
    return match.quote.length ? {...anchor, start, end, quote:match.quote} : null;
  }

  dictionary.setSourceSelection?.(key, selection);
  let dismissedRange;
  function showChip() {
    selectionFrame = 0;
    if (pressed && !dialog.open) return;
    const current = getSelection();
    const range = current.rangeCount && current.getRangeAt(0);
    if (dismissedRange && range && range.compareBoundaryPoints(Range.START_TO_START, dismissedRange) === 0 &&
        range.compareBoundaryPoints(Range.END_TO_END, dismissedRange) === 0) {
      toolbar.hidden = true;
      return;
    }
    dismissedRange = null;
    const blocked = Boolean(document.querySelector("dialog[open]"));
    const hasWord = dictionary.updateSelection(blocked);
    snapshot = blocked ? null : selection();
    chip.hidden = !snapshot;
    toolbar.hidden = !snapshot && !hasWord;
    if (toolbar.hidden) return;
    const rect = getSelection().getRangeAt(0).getBoundingClientRect();
    if (matchMedia('(pointer:coarse) and (max-width:600px)').matches) {
      // The system's lookup/copy controls and drag handles stay beside the text.
      const bar = document.querySelector('.mobile-bar').getBoundingClientRect();
      const bottom = (bar.height ? bar.top : innerHeight) - toolbar.offsetHeight - 8;
      const overlaps = rect.bottom > bottom && rect.top < bottom + toolbar.offsetHeight && rect.left < toolbar.offsetWidth + 8;
      toolbar.style.left = '8px';
      toolbar.style.top = Math.max(4, overlaps ? rect.top - toolbar.offsetHeight - 12 : bottom) + 'px';
    } else {
      toolbar.style.top = (rect.top > toolbar.offsetHeight + 8 ? rect.top - toolbar.offsetHeight - 8 :
        Math.min(innerHeight - toolbar.offsetHeight - 4, rect.bottom + 8)) + 'px';
      toolbar.style.left = Math.max(4, Math.min(innerWidth - toolbar.offsetWidth - 4, rect.left)) + 'px';
    }
  }
  function queueSelection() {
    if (!selectionFrame) selectionFrame = requestAnimationFrame(showChip);
  }
  document.addEventListener('selectionchange', queueSelection);
  window.addEventListener('scroll', () => { if (!toolbar.hidden) queueSelection(); }, {passive:true});
  window.addEventListener('resize', queueSelection);
  document.querySelector('#word-dictionary').addEventListener('close', () => {
    const sel = getSelection();
    dismissedRange = sel.rangeCount && !sel.isCollapsed ? sel.getRangeAt(0).cloneRange() : null;
    toolbar.hidden = true;
  });
  document.querySelector('#paper').addEventListener('pointerdown', () => { dismissedRange = null; });
  // Snapshot before the native button takes focus. Leave all events on the
  // reading surface alone, including long-press, copy and dictionary lookup.
  chip.addEventListener('pointerdown', () => { pressed = selection(); });
  chip.addEventListener('pointercancel', () => { pressed = null; queueSelection(); });
  window.addEventListener('pointerup', e => {
    if (pressed && !chip.contains(e.target)) { pressed = null; queueSelection(); }
  });
  chip.onmousedown = e => e.preventDefault();
  chip.onclick = () => {
    const selected = pressed || selection() || snapshot;
    pressed = null;
    if (selected && chapter()?.revision === selected.chapter_revision && chapter().url === selected.url)
      useSelection(selected);
  };
  function useSelection(selected) {
    if (selected.problem) toast(selected.problem, 'error');
    else openEditor(selected);
  }

  function paint() {
    paintFrame = 0;
    if (!window.CSS?.highlights || !window.Highlight) return;
    const body = paperBody(), ch = chapter();
    const groups = Object.fromEntries(Object.keys(colors).map(color => [color, new Highlight()]));
    for (const item of visibleItems) {
      if (!body || !ch || item.url !== ch.url || !Object.hasOwn(colors, item.color)) continue;
      const anchor = item.chapter_revision === ch.revision ? item : resolved.get(item.id);
      if (!anchor || anchor.chapter_revision !== ch.revision || anchor.url !== ch.url || anchor.quote !== item.quote) continue;
      const {start, end} = anchor, match = rawRange(ch, lines(), start, end);
      if (!match || match.quote !== item.quote) continue;
      const a = body.children[start.paragraph], b = body.children[end.paragraph];
      if (!a || !b) continue;
      const range = document.createRange();
      range.setStart(...novelTextPoint(a, projectionAt(start.paragraph).displayOffset(match.left)));
      range.setEnd(...novelTextPoint(b, projectionAt(end.paragraph).displayOffset(match.right, true)));
      groups[item.color].add(range);
    }
    for (const [color, group] of Object.entries(groups)) {
      if (group.size) CSS.highlights.set('novel-note-' + color, group);
      else CSS.highlights.delete('novel-note-' + color);
    }
  }
  function schedulePaint() { if (!paintFrame) paintFrame = requestAnimationFrame(paint); }
  async function chapterChanged() {
    const id = ++chapterRequest, ch = chapter();
    visibleItems = visibleItems.filter(it => it.url === ch?.url);
    pressed = snapshot = null; chip.hidden = toolbar.hidden = true;
    queueSelection();
    schedulePaint();
    if (!confirmed(ch)) return;
    try {
      const result = await request(paragraphPath(ch.url));
      if (id !== chapterRequest) return;
      visibleItems = result.items;
      schedulePaint();
    } catch { /* Opening the list retries the request and reports any error. */ }
  }

  function openDialog() {
    chip.hidden = toolbar.hidden = true;
    if (!dialog.open) {
      closeReaderToc();
      dialog.showModal();
    }
  }
  function editor(on) {
    list.hidden = on;
    form.hidden = !on;
    status.textContent = '';
  }
  function openEditor(item) {
    ++operation;
    draft = item;
    openDialog();
    editor(true);
    heading.textContent = item.id ? '修改划线批注' : '为选区添加批注';
    form.querySelector('blockquote').textContent = item.quote;
    form.elements.color.value = item.color || 'yellow';
    form.elements.note.value = item.note || '';
    (matchMedia('(pointer: coarse)').matches ? heading : form.elements.note).focus({preventScroll:true});
  }
  function action(label, fn) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = label; b.onclick = fn;
    return b;
  }
  function setWriting(value) {
    writing = value;
    for (const control of dialog.querySelectorAll('button,select,textarea')) control.disabled = value;
  }
  async function mutate(callback, after) {
    if (writing) return;
    setWriting(true);
    try {
      const result = await callback();
      chapterChanged();
      await after(result);
    } catch (e) { status.textContent = e.message; }
    finally { setWriting(false); }
  }

  async function locate(item) {
    const id = ++operation, pending = beginJump();
    const active = () => id === operation && dialog.open;
    status.textContent = '正在核对原文…';
    try {
      const {location} = await request('/' + encodeURIComponent(item.id) + '/resolve', 'POST', {});
      if (!active() || !pending()) return;
      if (location?.url !== item.url || location.quote !== item.quote || !location.revision ||
          !Number.isSafeInteger(location.index) || location.index < 1) throw Error(stale);
      await read(location, active, () => {
        resolved.set(item.id, {...location, chapter_revision:location.revision});
        if (!visibleItems.some(it => it.id === item.id)) visibleItems.push(item);
        dialog.close();
        schedulePaint();
      }, (ch, raw) => {
        const match = rawRange(ch, raw, location.start, location.end);
        if (!match || match.quote !== location.quote) throw Error(stale);
        const paragraph = location.start.paragraph;
        return match.left === raw[paragraph].length && paragraph < location.end.paragraph
          ? {paragraph:paragraph + 1, offset:0} : {paragraph, offset:match.left};
      });
    } catch (e) { if (active()) status.textContent = e.message; }
  }

  function row(item) {
    const li = document.createElement('li'), title = document.createElement('strong');
    const excerpt = document.createElement('blockquote'), note = document.createElement('p');
    const actions = document.createElement('div');
    title.textContent = item.title + ' · ' + colors[item.color];
    const ch = chapter();
    if (ch?.url === item.url && ch.revision !== item.chapter_revision && resolved.get(item.id)?.chapter_revision !== ch.revision)
      title.textContent += ' · 原章已改版，回定位时核对';
    excerpt.textContent = item.quote;
    note.className = 'annotation-note'; note.textContent = item.note;
    actions.className = 'annotation-actions';
    const controls = () => actions.replaceChildren(action('回到原文', () => locate(item)),
      action('修改', () => openEditor(item)), action('删除', () => {
        ++operation;
        status.textContent = '确认删除这条划线及批注？';
        actions.replaceChildren(action('确认删除', () => mutate(
          () => request('/' + encodeURIComponent(item.id) + '?revision=' + encodeURIComponent(item.revision), 'DELETE'),
          () => { resolved.delete(item.id); return showList('已删除笔记。'); })), action('取消删除', () => { controls(); status.textContent = ''; }));
        actions.lastChild.focus();
      }));
    controls();
    li.dataset.annotationId = item.id;
    li.append(title, excerpt);
    if (item.note) li.append(note);
    li.append(annotationTags(key, item, () => {}));
    li.append(actions);
    return li;
  }
  async function showList(message = '', savedId) {
    const id = ++operation;
    draft = null;
    openDialog(); editor(false);
    heading.textContent = '划线笔记';
    rows.replaceChildren();
    const url = chapter()?.url;
    if (scope.value === 'chapter' && !url) { status.textContent = '请先打开章节。'; return; }
    status.textContent = '正在读取笔记…';
    try {
      const {items} = await request(scope.value === 'chapter' ? paragraphPath(url) : '');
      if (id !== operation || !dialog.open) return;
      rows.replaceChildren(...items.map(row));
      if (savedId) {
        const saved = [...rows.children].find(li => li.dataset.annotationId === savedId);
        if (saved) { saved.tabIndex = -1; saved.focus(); }
      }
      status.textContent = message || (items.length ? '共 ' + items.length + ' 条笔记。' : '还没有划线笔记。');
      if (url === chapter()?.url) {
        ++chapterRequest;
        visibleItems = items.filter(it => it.url === url);
        schedulePaint();
      }
    } catch (e) { if (id === operation) status.textContent = [message, e.message].filter(Boolean).join(' '); }
  }
  form.onsubmit = e => {
    e.preventDefault();
    if (!draft) return;
    const {id, revision, url, chapter_revision, start, end, quote} = draft;
    const color = form.elements.color.value, note = form.elements.note.value;
    mutate(() => id ? request('/' + encodeURIComponent(id), 'POST', {revision, color, note}) :
      request('', 'POST', {url, chapter_revision, start, end, quote, color, note}), result => showList('划线笔记已保存。', result.item.id));
  };
  opener.onclick = () => showList();
  field('[data-refresh]').onclick = () => showList();
  scope.onchange = () => showList();
  field('[data-close]').onclick = () => dialog.close();
  field('[data-cancel]').onclick = () => draft?.id ? showList() : dialog.close();
  dialog.addEventListener('cancel', e => { if (writing) e.preventDefault(); });
  dialog.addEventListener('close', () => {
    if (!dialog.open) { ++operation; draft = pressed = snapshot = null; queueSelection(); }
  });
  document.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.repeat || e.ctrlKey || e.metaKey || !e.altKey || !e.shiftKey ||
        e.code !== 'KeyN' || document.querySelector('dialog[open], #m-sheet.open') ||
        e.target.closest?.('textarea,input,select,[contenteditable=true]')) return;
    e.preventDefault();
    const selected = selection();
    if (selected) useSelection(selected); else showList();
  });
  // A bookmark or search can split an existing paragraph around its own <mark>.
  // Rebuild live ranges without rewriting those nodes or the native selection.
  new MutationObserver(schedulePaint).observe(document.querySelector('#paper'), {childList:true, subtree:true, characterData:true});
  async function openFromTopic(ident) {
    const id = ++operation;
    openDialog(); editor(false);
    status.textContent = '正在核对摘录…';
    try {
      const {item} = await request('/' + encodeURIComponent(ident));
      if (id !== operation || !dialog.open) return;
      rows.replaceChildren(row(item));
      await locate(item);
    } catch (e) { if (id === operation && dialog.open) status.textContent = e.message; }
  }
  return {chapterChanged, openFromTopic, displayChanged() { schedulePaint(); queueSelection(); }};
}
