// Keep text offsets, not line numbers: a line may rewrap or cross a CSS column.
function bindNovelReadingGuide(layout, onNavigate) {
  const paper = document.querySelector('#paper');
  const toolbar = document.querySelector('#novel-guide');
  const picker = toolbar.querySelector('select');
  const [previous, next] = toolbar.querySelectorAll('button');
  const band = document.querySelector('#novel-guide-band');
  const status = document.querySelector('#novel-guide-status');
  let mode = 'off', body = null, current = null, offset = 0, frame = 0;

  function flowBox() { return body.parentElement.getBoundingClientRect(); }

  // Search marks can split a rendered paragraph across several text nodes.
  function textGeometry(p) {
    const nodes = [];
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    let length = 0;
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (node.length) nodes.push({node, start:length, end:length + node.length});
      length += node.length;
    }
    const range = new Range();
    const flow = flowBox();
    const stride = flow.width + (parseFloat(getComputedStyle(body.parentElement).columnGap) || 0);
    function rect(i) {
      const {node, start} = nodes.find(part => i < part.end);
      range.setStart(node, i - start);
      range.setEnd(node, i - start + 1);
      return range.getBoundingClientRect();
    }
    // Compare in reading order, even where consecutive columns share y coordinates.
    function column(x) { return Math.floor((x - flow.left + .5) / stride); }
    function firstAt(columnIndex, y) {
      let low = 0, high = length;
      while (low < high) {
        const mid = Math.floor((low + high) / 2);
        const r = rect(mid);
        const col = column((r.left + r.right) / 2);
        if (col < columnIndex || (col === columnIndex && (r.top + r.bottom) / 2 < y)) low = mid + 1;
        else high = mid;
      }
      return low;
    }
    function line(i) {
      const r = rect(i);
      const col = column((r.left + r.right) / 2);
      const center = (r.top + r.bottom) / 2;
      const half = parseFloat(getComputedStyle(p).lineHeight) / 2;
      return {start:firstAt(col, center - half), end:firstAt(col, center + half),
        top:center - half, bottom:center + half};
    }
    return {rect, line, length, column, firstAt};
  }

  function setCurrent(p, i = 0) {
    if (p !== current) {
      current?.classList.remove('guide-current');
      current?.removeAttribute('aria-current');
      current = p;
      current?.classList.add('guide-current');
      current?.setAttribute('aria-current', 'true');
    }
    offset = Math.max(0, Math.min(i, (p?.textContent.length || 1) - 1));
  }

  function prepare() {
    const newBody = mode !== 'off' ? paper.querySelector('.reader-flow .body') : null;
    if (body !== newBody) {
      body = newBody;
      setCurrent(null);
      status.textContent = '';
      const options = document.createDocumentFragment();
      for (let i = 0; i < (body?.children.length || 0); i++) {
        options.append(new Option('第 ' + (i + 1) + ' 段', String(i)));
      }
      picker.replaceChildren(options);
    }
    toolbar.hidden = !body?.children.length;
    band.hidden = true;
    if (toolbar.hidden) delete paper.dataset.guide;
    else paper.dataset.guide = mode;
    const unit = mode === 'line' ? '行' : '段';
    previous.textContent = '上一' + unit;
    next.textContent = '下一' + unit;
  }

  function bounds() {
    const flow = flowBox();
    const dock = document.querySelector('#chapter-dock').getBoundingClientRect();
    return {left:flow.left, right:flow.right,
      top:Math.max(0, toolbar.getBoundingClientRect().bottom, flow.top),
      bottom:Math.min(flow.bottom, dock.height ? dock.top : innerHeight)};
  }
  function visible(r, view) {
    return r.right > view.left + .5 && r.left < view.right - .5 &&
      r.bottom > view.top && r.top < view.bottom;
  }
  function visibleCurrent(view) {
    if (mode === 'line' && current.textContent.length) {
      return visible(textGeometry(current).rect(offset), view);
    }
    return Array.from(current.getClientRects()).some(r => visible(r, view));
  }

  function paint(announce = false) {
    band.hidden = true;
    if (!current?.isConnected) return;
    const index = Array.prototype.indexOf.call(body.children, current);
    picker.selectedIndex = index;
    let atStart = true, atEnd = true;
    let excerpt = current.textContent || current.querySelector('img')?.alt || '插图';
    if (mode === 'line' && current.textContent.length) {
      const g = textGeometry(current);
      const line = g.line(offset);
      atStart = line.start === 0;
      atEnd = line.end === g.length;
      excerpt = excerpt.slice(line.start, line.end);
      const view = bounds();
      const top = Math.max(view.top, line.top), bottom = Math.min(view.bottom, line.bottom);
      if (bottom > top && visible(g.rect(offset), view)) {
        Object.assign(band.style, {left:view.left + 'px', width:(view.right - view.left) + 'px',
          top:top + 'px', height:(bottom - top) + 'px'});
        band.hidden = false;
      }
    }
    const focused = document.activeElement;
    previous.disabled = index === 0 && atStart;
    next.disabled = index === body.children.length - 1 && atEnd;
    if (focused === previous && previous.disabled) (next.disabled ? picker : next).focus({preventScroll:true});
    if (focused === next && next.disabled) (previous.disabled ? picker : previous).focus({preventScroll:true});
    if (announce) status.textContent = picker.selectedOptions[0].text + '，' + excerpt.slice(0, 100);
  }

  function follow(anchor) {
    if (toolbar.hidden || !body?.isConnected) return;
    const p = body.children[Math.max(0, anchor?.paragraph ?? 0)];
    setCurrent(p || body.firstElementChild, (anchor && anchor.paragraph >= 0 ? layout.visualOffset(anchor) : 0) || 0);
    paint();
  }
  function resume() {
    if (!toolbar.hidden) follow(layout.capture());
  }

  function position() {
    if (!current?.isConnected) return null;
    const paragraph = Array.prototype.indexOf.call(body.children, current);
    return layout.anchorAt(paragraph, offset, 12);
  }

  function navigate(index, i = 0) {
    const p = body?.children[index];
    if (!p) return;
    setCurrent(p, i);
    const view = bounds();
    const r = current.textContent ? textGeometry(current).rect(offset) : current.getClientRects()[0];
    if (paper.classList.contains('paged') || !visible(r, view) || r.top < view.top || r.bottom > view.bottom) {
      layout.place(position());
    }
    paint(true);
    onNavigate();
  }
  function step(direction) {
    if (!current?.isConnected || (direction < 0 ? previous : next).disabled) return;
    const index = picker.selectedIndex;
    if (mode === 'line') {
      const g = textGeometry(current);
      if (g.length) {
        const line = g.line(offset);
        if (direction > 0 && line.end < g.length) return navigate(index, line.end);
        if (direction < 0 && line.start > 0) return navigate(index, g.line(line.start - 1).start);
      }
      if (direction < 0 && index > 0) return navigate(index - 1, body.children[index - 1].textContent.length - 1);
    }
    navigate(index + direction);
  }
  previous.onclick = () => step(-1);
  next.onclick = () => step(1);
  picker.onchange = () => navigate(picker.selectedIndex);
  paper.addEventListener('click', event => {
    const p = event.target.closest('.body > p');
    if (!p || p.parentElement !== body || !getSelection().isCollapsed) return;
    const g = textGeometry(p);
    const half = parseFloat(getComputedStyle(p).lineHeight) / 2;
    const index = Array.prototype.indexOf.call(body.children, p);
    navigate(index, g.firstAt(g.column(event.clientX), event.clientY - half));
  });
  document.addEventListener('keydown', event => {
    if (toolbar.hidden || event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey ||
        event.metaKey || event.shiftKey || !['ArrowUp', 'ArrowDown'].includes(event.key) ||
        document.querySelector('dialog[open], #m-sheet.open, .reader-side.open') ||
        event.target.isContentEditable || !getSelection().isCollapsed) return;
    if (event.target !== document.body && event.target !== paper &&
        !event.target.closest('#paper p, #paper h1, #novel-guide button, #m-settings, #desktop-settings')) return;
    event.preventDefault();
    step(event.key === 'ArrowUp' ? -1 : 1);
  });

  function syncScroll() {
    const covered = () => document.querySelector('dialog[open], #m-sheet.open, .reader-side.open');
    if (!current?.isConnected || frame || covered()) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      if (!current?.isConnected || covered()) return;
      if (visibleCurrent(bounds())) paint();
      else resume();
    });
  }
  window.addEventListener('scroll', syncScroll, {passive:true});
  paper.addEventListener('scroll', syncScroll, true); // Horizontal page turns.
  function reflow() {
    if (!current?.isConnected) return;
    // The page anchor can be several columns into the same focused paragraph.
    // Let the reader restore that passage before checking the paragraph.
    if (mode === 'paragraph') return syncScroll();
    if (paper.classList.contains('paged') || !visibleCurrent(bounds())) layout.place(position());
    paint();
  }
  window.addEventListener('resize', reflow);
  // Revealing sticky controls changes the usable reading edge. Keep the
  // chosen line instead of letting the resulting scroll select its successor.
  new MutationObserver(reflow).observe(document.body,
    {attributes:true, attributeFilter:['data-novel-tools-hidden']});
  paper.addEventListener('load', syncScroll, true);
  new MutationObserver(() => {
    if (body && !body.isConnected) prepare(); // A retry or missing chapter replaced the text.
  }).observe(paper, {childList:true});

  function setMode(value) {
    if (mode === value) return;
    const anchor = layout.capture();
    const preserve = window.scrollY > 0 || paper.classList.contains('paged');
    mode = value;
    prepare();
    if (preserve && anchor) layout.place(anchor);
    if (!current || !visibleCurrent(bounds())) resume();
    else paint();
  }
  return {setMode, prepare, resume, reflow, follow, position};
}
