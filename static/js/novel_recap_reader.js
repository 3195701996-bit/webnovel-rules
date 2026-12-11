// A paragraph can span many screens (and horizontal columns). Start from a
// caret on screen and measure each character before including it in a passage.
function bindNovelRecapReader({key, paper, chapter, projectionAt, previewing}) {
  if (globalThis.readerPrivate) return {duringJump: (_current, action) => action()};
  const endpoint = '/api/books/' + encodeURIComponent(key) + '/recap/passages';
  const dwell = 1200;
  let timer, generation = 0, pendingJump, sending = false, lastSent = '';

  function foreground() {
    return !pendingJump?.() && !previewing() && !document.hidden && document.hasFocus() &&
      !paper.hasAttribute('aria-busy') &&
      !document.querySelector('dialog[open], #m-sheet.open, #toc-overlay.active');
  }

  function caretAt(x, y) {
    if (document.caretPositionFromPoint) {
      const caret = document.caretPositionFromPoint(x, y);
      return caret && {node:caret.offsetNode, offset:caret.offset};
    }
    const caret = document.caretRangeFromPoint?.(x, y);
    return caret && {node:caret.startContainer, offset:caret.startOffset};
  }

  function* visibleRun(node, offset, p, box) {
    const range = document.createRange();
    const value = node.data;
    let left = offset, count = 0;
    if (/[\uDC00-\uDFFF]/.test(value.charAt(offset))) --left;
    let right = left;
    function visible(a, b) {
      range.setStart(node, a);
      range.setEnd(node, b);
      const rects = range.getClientRects();
      if (!rects.length) return false;
      for (const r of rects) {
        if (!r.width || !r.height || r.left < box.left || r.right > box.right ||
            r.top < box.top || r.bottom > box.bottom) return false;
        // A fixed toolbar or reading aid can cover text inside the viewport.
        const dx = Math.min(1, r.width / 2), dy = Math.min(1, r.height / 2);
        for (const x of [r.left + dx, r.right - dx])
          for (const y of [r.top + dy, r.bottom - dy])
            if (!p.contains(document.elementFromPoint(x, y))) return false;
      }
      return true;
    }
    // Range geometry on a very large text node can be expensive. Keep the
    // main thread available even when only a short excerpt fits this sample.
    const limit = value.length > 32768 ? 48 : 160;
    while (left > 0 && count < limit / 2) {
      yield;
      const previous = left - (/[\uDC00-\uDFFF]/.test(value[left - 1]) ? 2 : 1);
      if (!visible(previous, left)) break;
      left = previous;
      ++count;
    }
    while (right < value.length && count < limit) {
      yield;
      const next = right + (value.codePointAt(right) > 0xffff ? 2 : 1);
      if (!visible(right, next)) break;
      right = next;
      ++count;
    }
    if (!count) return null;
    // An excerpt mark can split the displayed paragraph into several nodes.
    range.selectNodeContents(p);
    range.setEnd(node, 0);
    const prefix = range.toString().length;
    return [prefix + left, prefix + right];
  }

  function codePoints(text, from, to) {
    let count = 0;
    for (let i = from; i < to; i += text.codePointAt(i) > 0xffff ? 2 : 1) ++count;
    return count;
  }

  function* measurePassages() {
    const ch = chapter();
    const body = paper.querySelector('.reader-flow > .body');
    if (!ch?.revision || !ch.url || !body) return null;
    const flow = body.parentElement.getBoundingClientRect();
    const view = window.visualViewport;
    const left = Math.max(flow.left, view?.offsetLeft ?? 0);
    const top = Math.max(flow.top, view?.offsetTop ?? 0);
    const right = Math.min(flow.right, view ? view.offsetLeft + view.width : innerWidth);
    const bottom = Math.min(flow.bottom, view ? view.offsetTop + view.height : innerHeight);
    if (right <= left || bottom <= top) return null;
    const box = {left, top, right, bottom};
    const passages = new Map();
    for (let y = top + 2; y < bottom && passages.size < 12; y += 18) {
      for (const x of [(left + right) / 2, left + 4, right - 4]) {
        yield;
        const p = document.elementFromPoint(x, y)?.closest('p[data-recap-paragraph]');
        if (p?.parentElement !== body || passages.has(p)) continue;
        const caret = caretAt(x, y);
        if (caret?.node.nodeType !== Node.TEXT_NODE || !p.contains(caret.node)) continue;
        const run = yield* visibleRun(caret.node, caret.offset, p, box);
        if (!run) continue;
        const paragraph = Number(p.dataset.recapParagraph), projection = projectionAt(paragraph);
        if (p.textContent !== projection.text) continue;
        // Snap partial display aliases inwards before converting UTF-16 to
        // original code points. Only an entirely visible replacement counts.
        const a = projection.sourceOffset(run[0], true), b = projection.sourceOffset(run[1]);
        if (b <= a) continue;
        const start = codePoints(projection.raw, 0, a);
        const end = start + codePoints(projection.raw, a, b);
        passages.set(p, {paragraph, start, end});
      }
    }
    return passages.size ? {chapter_url:ch.url, revision:ch.revision,
      passages:[...passages.values()].sort((a, b) => a.paragraph - b.paragraph)} : null;
  }

  async function snapshot(current) {
    const scan = measurePassages();
    // A layout flush can consume a whole slice before the first glyph. Resume
    // the same scan next frame only while its original reading view is active.
    while (current === generation && foreground()) {
      const deadline = performance.now() + 10;
      do {
        const step = scan.next();
        if (step.done) return step.value;
      } while (performance.now() < deadline);
      await new Promise(requestAnimationFrame);
    }
    return null;
  }

  function confirmed(first, second) {
    if (!second || second.chapter_url !== first.chapter_url || second.revision !== first.revision) return null;
    const before = new Map(first.passages.map(span => [span.paragraph, span]));
    const passages = [];
    for (const {paragraph, start, end} of second.passages) {
      const previous = before.get(paragraph);
      if (!previous) continue;
      const left = Math.max(start, previous.start), right = Math.min(end, previous.end);
      if (left < right) passages.push({paragraph, start:left, end:right});
    }
    return passages.length ? JSON.stringify({...first, passages}) : null;
  }

  function restart() {
    ++generation;
    clearTimeout(timer);
    if (document.hidden || !document.hasFocus()) return;
    const current = generation;
    timer = setTimeout(async () => {
      const first = await snapshot(current);
      if (!first || current !== generation) return;
      timer = setTimeout(async () => {
        if (current !== generation || sending) return;
        const body = confirmed(first, await snapshot(current));
        if (current !== generation || !body || body === lastSent) return;
        sending = true;
        try {
          const response = await fetch(endpoint, {method:'POST', headers:{'Content-Type':'application/json'}, body});
          if (response.ok && (await response.json()).ok) lastSent = body;
        } catch { /* A later foreground, scroll or online event retries a fresh view. */ }
        finally {
          sending = false;
          if (generation !== current) restart();
        }
      }, dwell);
    }, 100);
  }

  const observer = new MutationObserver(restart);
  observer.observe(paper, {subtree:true, childList:true, characterData:true, attributes:true,
    attributeFilter:['aria-busy', 'class', 'style']});
  observer.observe(document.body, {attributes:true, attributeFilter:['data-novel-tools-hidden']});
  for (const panel of document.querySelectorAll('#m-sheet, #toc-overlay'))
    observer.observe(panel, {attributes:true, attributeFilter:['class']});
  for (const dialog of document.querySelectorAll('dialog'))
    observer.observe(dialog, {attributes:true, attributeFilter:['open']});
  for (const name of ['scroll', 'visibilitychange']) document.addEventListener(name, restart, true);
  for (const name of ['blur', 'resize', 'pageshow', 'online']) window.addEventListener(name, restart);
  document.querySelector('#chapter-seek').addEventListener('change', restart);
  window.addEventListener('focus', () => { lastSent = ''; restart(); });
  window.addEventListener('pagehide', () => { ++generation; clearTimeout(timer); });
  window.visualViewport?.addEventListener('resize', restart);
  window.visualViewport?.addEventListener('scroll', restart);
  new ResizeObserver(restart).observe(paper);
  document.fonts?.addEventListener('loadingdone', restart);
  return {
    async duringJump(current, action) {
      pendingJump = current;
      restart();
      try { return await action(); }
      finally {
        if (pendingJump === current) { pendingJump = null; restart(); }
      }
    }
  };
}
