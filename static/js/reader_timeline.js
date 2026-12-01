// One stop per known chapter boundary or stored position. Unopened chapters
// don't have a measured page/paragraph count, so this scale is ordinal.
function bindReadingTimeline({snapshot, generation, loadMarks, go, onClose}) {
  const dialog = document.querySelector('#reading-timeline');
  const opener = document.querySelector('.timeline-open');
  const find = selector => dialog.querySelector(selector);
  const range = find('input'), ticks = find('.timeline-ticks'), members = find('select');
  const preview = find('output'), status = find('[data-status]'), confirm = find('[data-go]');
  let points = [], groups = [], currentGroup = -1, original = 0;
  let origin, ticket, pointer = null, busy = false;

  function paint() {
    const i = Number(range.value), point = points[i];
    if (!point) return;
    preview.textContent = point.name + (point.disabled ? ' · ' + point.disabled : '');
    range.setAttribute('aria-valuetext', preview.textContent);
    confirm.disabled = busy || !!point.disabled;
    const groupIndex = groups.findIndex(g => i >= g.start && i <= g.end);
    if (groupIndex < 0) return;
    const group = groups[groupIndex];
    if (groupIndex !== currentGroup) {
      ticks.children[currentGroup]?.removeAttribute('data-selected');
      ticks.children[groupIndex].setAttribute('data-selected', '');
      currentGroup = groupIndex;
      find('[data-members]').hidden = group.start === group.end;
      members.replaceChildren();
      if (group.start !== group.end) {
        const options = document.createDocumentFragment();
        for (let j = group.start; j <= group.end; j++) options.append(new Option(points[j].name, j));
        members.append(options);
      }
    }
    members.value = String(i);
  }
  function sameLocation(a, b) {
    return a.chapter === b.chapter &&
      (a.mark?.at ?? a.chapter.startAt) === (b.mark?.at ?? b.chapter.startAt) &&
      (a.mark?.offset ?? 0) === (b.mark?.offset ?? 0);
  }
  function regroup() {
    if (!dialog.open || !points.length) return;
    const width = ticks.clientWidth;
    const font = parseFloat(getComputedStyle(ticks).fontSize);
    const slots = Math.max(1, Math.min(points.length, Math.floor(width / (4.4 * font))));
    groups = [];
    const labels = document.createDocumentFragment();
    for (let start = 0; start < points.length;) {
      const slot = Math.floor(start * slots / points.length);
      let end = Math.ceil((slot + 1) * points.length / slots) - 1;
      // The file and the reader may both name the same original page or text offset.
      while (end + 1 < points.length && sameLocation(points[end], points[end + 1])) end++;
      const label = document.createElement('span');
      const group = points.slice(start, end + 1);
      const boundary = group.some(p => !p.mark);
      const bookmark = group.some(p => p.mark);
      const kind = boundary && bookmark ? '界/签' : boundary ? '章界' : '书签';
      label.textContent = kind + (end > start ? '×' + group.length : '');
      label.style.left = ((start + end) / 2 / Math.max(1,points.length - 1) * 100) + '%';
      if (start === end && start === 0) label.dataset.edge = 'start';
      else if (start === end && end === points.length - 1) label.dataset.edge = 'end';
      labels.append(label);
      groups.push({start, end});
      start = end + 1;
    }
    ticks.replaceChildren(labels);
    currentGroup = -1;
    paint();
  }
  function build(chapters, marks) {
    const counts = new Map(), byChapter = new Map();
    for (const chapter of chapters) counts.set(chapter.key, (counts.get(chapter.key) || 0) + 1);
    for (const mark of marks) {
      if (counts.get(mark.key) !== 1) continue;
      if (!byChapter.has(mark.key)) byChapter.set(mark.key, []);
      byChapter.get(mark.key).push(mark);
    }
    points = [];
    original = 0;
    for (const chapter of chapters) {
      const disabled = !chapter.key || counts.get(chapter.key) > 1 ? '章节标识不唯一' : chapter.disabled;
      if (chapter.key === origin.key) original = points.length;
      points.push({chapter, name:chapter.name + ' · ' + (chapter.boundary || '章首'), disabled});
      const saved = byChapter.get(chapter.key) || [];
      saved.sort((a,b) => a.at - b.at || a.offset - b.offset);
      for (const mark of saved) {
        if (chapter.key === origin.key && (mark.at < origin.at ||
            (mark.at === origin.at && mark.offset <= origin.offset))) original = points.length;
        points.push({chapter, mark, name:chapter.name + ' · ' + mark.name, disabled:disabled || mark.disabled});
      }
    }
    range.max = String(Math.max(0,points.length - 1));
    range.value = String(original);
    range.disabled = points.length <= 1;
    find('[data-controls]').hidden = !points.length;
    regroup();
  }
  async function open() {
    ticket?.abort();
    ticket = new AbortController();
    const {signal} = ticket;
    origin = snapshot();
    origin.generation = generation();
    points = []; pointer = null; busy = false; members.disabled = false;
    find('[data-controls]').hidden = true;
    find('[data-retry]').hidden = true;
    if (!dialog.open) dialog.showModal();
    if (!origin.key || !origin.chapters.length) {
      status.textContent = '当前没有已打开的可读章节。';
      return;
    }
    status.textContent = '正在读取本书标记…';
    let marks = [], notice = '';
    try {
      const result = await loadMarks(signal);
      marks = result.marks;
      notice = result.notice || '';
    } catch (error) {
      if (signal.aborted) return;
      notice = '书签读取失败。' + error.message;
      find('[data-retry]').hidden = false;
    }
    if (signal.aborted || !dialog.open) return;
    build(origin.chapters, marks);
    const saved = points.length - origin.chapters.length;
    const skipped = marks.length - saved;
    status.textContent = [origin.chapters.length + ' 个章界', saved + ' 个书签',
      skipped ? skipped + ' 个书签无法在当前目录定位' : '', notice].filter(Boolean).join(' · ');
  }
  async function commit() {
    const point = points[Number(range.value)];
    if (busy || !point || !dialog.open) return;
    if (point.disabled) { status.textContent = point.disabled; return; }
    if (generation() !== origin.generation) {
      status.textContent = '阅读位置已变化，请重新读取时间线。';
      find('[data-retry]').hidden = false;
      return;
    }
    const {signal} = ticket;
    busy = true;
    const previousFocus = document.activeElement;
    find('[data-close]').focus({preventScroll:true});
    range.disabled = members.disabled = confirm.disabled = true;
    status.textContent = '正在定位…';
    try {
      await go(point, {signal, active:() => !signal.aborted && dialog.open, close:() => dialog.close(), dialog});
    } catch (error) {
      if (!signal.aborted && dialog.open) status.textContent = error.message;
    } finally {
      if (!signal.aborted && dialog.open) {
        busy = false; members.disabled = false; range.disabled = points.length <= 1;
        paint();
        if (document.activeElement === find('[data-close]')) previousFocus?.focus({preventScroll:true});
      }
    }
  }
  range.addEventListener('input', paint);
  range.addEventListener('change', paint);
  members.onchange = () => { range.value = members.value; paint(); };
  range.addEventListener('pointerdown', e => {
    if (e.button !== 0 || !e.isPrimary) { cancelDrag(); return; }
    pointer = e.pointerId;
    range.setPointerCapture(pointer);
  });
  range.addEventListener('pointerup', e => {
    if (e.pointerId !== pointer) return;
    pointer = null;
    commit();
  });
  function cancelDrag() {
    if (pointer === null) return;
    pointer = null; range.value = original; paint();
  }
  for (const event of ['pointercancel','lostpointercapture']) range.addEventListener(event, cancelDrag);
  window.addEventListener('resize', cancelDrag);
  window.addEventListener('blur', cancelDrag);
  range.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); if (!e.repeat) commit(); }
  });
  new ResizeObserver(regroup).observe(ticks);
  opener.onclick = open;
  confirm.onclick = commit;
  find('[data-retry]').onclick = open;
  find('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented) {
      event.preventDefault();
      dialog.close();
    }
  });
  dialog.addEventListener('close', () => {
    // Native close events are queued. A fresh open already owns its request and controls.
    if (dialog.open) return;
    ticket?.abort(); pointer = null; busy = false; members.disabled = false;
    onClose?.();
  });
}
