// Reading positions refer to the rendered heading (-1) or paragraph, plus a
// character on the first visible line. Page numbers and document heights change
// when fonts, margins or the viewport change.
function bindNovelReaderLayout(onTurn, rawTextAt) {
  const paper = document.querySelector('#paper');
  const controls = document.querySelector('#reader-pages');
  const previous = controls.querySelector('[data-turn="-1"]');
  const next = controls.querySelector('[data-turn="1"]');
  const counter = controls.querySelector('output');
  let paged = false;
  let flow = null;
  let pageAnchor = null;

  function edge() {
    const bar = document.querySelector('.topbar');
    const guide = document.querySelector('#novel-guide');
    const toolbarHeight = guide?.offsetHeight || 0;
    return toolbarHeight + (getComputedStyle(bar).position === 'sticky' ? Math.max(0, bar.getBoundingClientRect().bottom) : 0);
  }

  function paragraphAt(index) {
    return index === -1 ? flow?.querySelector('h1') : flow?.querySelector('.body')?.children[index];
  }

  // Layout and history anchors use original UTF-16 offsets. Display variants
  // preserve code points one-for-one, but 鋐 and 𬭎 occupy different DOM lengths.
  function mapOffset(paragraph, offset, toSource) {
    if (!offset) return offset;
    const raw = rawTextAt(paragraph) ?? '';
    const display = paragraphAt(paragraph).textContent;
    const from = toSource ? display : raw;
    if (/[\uDC00-\uDFFF]/.test(from.charAt(offset))) offset--;
    if (raw === display) return offset;
    const target = toSource ? raw : display;
    const to = target[Symbol.iterator]();
    let i = 0, j = 0;
    for (const char of from) {
      if (i >= offset) break;
      const next = to.next();
      // Image placeholders have a source marker and no rendered text nodes.
      if (next.done) return target.length;
      i += char.length;
      j += next.value.length;
    }
    return j;
  }
  const sourceOffset = (paragraph, offset) => mapOffset(paragraph, offset, true);
  const displayOffset = (paragraph, offset) => mapOffset(paragraph, offset, false);

  function metrics() {
    const stride = flow.getBoundingClientRect().width + parseFloat(getComputedStyle(flow).columnGap);
    const last = Math.round((flow.scrollWidth - flow.clientWidth) / stride);
    return {stride, last, page: Math.round(flow.scrollLeft / stride)};
  }

  function goToPage(n) {
    const {stride, last} = metrics();
    const page = Math.max(0, Math.min(n, last));
    flow.scrollTo({left: page * stride, behavior: 'instant'});
    counter.value = (page + 1) + ' / ' + (last + 1) + ' 屏';
    previous.disabled = page === 0;
    next.disabled = page === last;
  }

  // A paragraph can span several CSS columns. Its union bounding box cannot
  // identify the page of a particular character.
  function characterRect(node, offset) {
    const range = document.createRange();
    range.setStart(node, offset);
    range.setEnd(node, offset + 1);
    return range.getBoundingClientRect();
  }

  function firstAfter(length, before) {
    let low = 0, high = length;
    while (low < high) {
      const mid = (low + high) >>> 1;
      if (before(mid)) low = mid + 1;
      else high = mid;
    }
    return low;
  }

  function capture() {
    if (!flow?.isConnected) return null;
    const top = edge();
    const left = flow.getBoundingClientRect().left;
    const before = rect => paged ? rect.right <= left + 0.5 : rect.bottom <= top;
    const paras = flow.querySelector('.body').children;
    let paragraph = -1;
    if (paras.length && before(paragraphAt(-1).getBoundingClientRect())) {
      paragraph = Math.min(paras.length - 1, firstAfter(paras.length, i => {
        const fragments = paras[i].getClientRects();
        return before(fragments[fragments.length - 1]);
      }));
    }
    const element = paragraphAt(paragraph);
    const box = element.getClientRects()[0];
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
    let base = 0;
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const offset = firstAfter(node.length, i => before(characterRect(node, i)));
      if (offset < node.length) {
        const rect = characterRect(node, offset);
        return {paragraph, offset: sourceOffset(paragraph, base + offset), inset: paged ? 0 : rect.top - top};
      }
      base += node.length;
    }
    // Images have no text nodes. Preserve the visible fraction of tall images.
    const fraction = Math.max(0, Math.min(1, (top - box.top) / Math.max(1, box.height)));
    return {paragraph, fraction, inset: paged ? 0 : box.top + fraction * box.height - top};
  }

  function rectFor(element, offset) {
    if (offset != null) {
      const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        const node = walker.currentNode;
        if (offset < node.length) return characterRect(node, offset);
        offset -= node.length;
      }
    }
    return element.getClientRects()[0];
  }

  function characterNumber({paragraph, offset}) {
    if (paragraph < 0 || offset == null) return null;
    if (offset === 0) return 1;
    const text = rawTextAt(paragraph);
    // Readers count Unicode characters. DOM Range offsets use UTF-16 units.
    return Array.from(text.slice(0, offset)).length + 1;
  }

  function measuredAnchor({paragraph, offset, fraction}) {
    const rect = rectFor(paragraphAt(paragraph), displayOffset(paragraph, offset));
    return {paragraph, offset, fraction,
      inset: paged ? 0 : rect.top + (fraction || 0) * rect.height - edge()};
  }

  function place(anchor, focus = false) {
    const element = paragraphAt(anchor.paragraph);
    if (!element) return;
    const rect = rectFor(element, displayOffset(anchor.paragraph, anchor.offset));
    if (paged) {
      const {stride} = metrics();
      const x = flow.scrollLeft + rect.left - flow.getBoundingClientRect().left;
      goToPage(Math.floor((x + 0.5) / stride));
      if (focus) window.scrollTo({top:0, behavior:'instant'});
      pageAnchor = anchor;
    } else {
      const top = rect.top + (anchor.fraction || 0) * rect.height - edge() - (anchor.inset ?? 12);
      window.scrollBy({top, behavior:'instant'});
    }
    if (focus) {
      element.tabIndex = -1;
      element.focus({preventScroll:true});
    }
  }

  function setMode(value) {
    paged = value === 'paged';
    paper.classList.toggle('paged', paged);
    controls.hidden = !paged || !flow?.isConnected;
    if (paged && flow?.isConnected) window.scrollTo({top:0, behavior:'instant'});
  }

  function reflowPage() {
    if (paged && flow?.isConnected && pageAnchor) place(pageAnchor);
  }
  const observer = new ResizeObserver(reflowPage);
  // Loading a previously unsized illustration can change column breaks
  // without changing the flow container's dimensions.
  paper.addEventListener('load', event => { if (event.target.tagName === 'IMG') reflowPage(); }, true);

  function rendered(pct) {
    observer.disconnect();
    flow = paper.querySelector('.reader-flow');
    controls.hidden = !paged;
    if (paged) {
      window.scrollTo({top:0, behavior:'instant'});
      goToPage(Math.round(metrics().last * pct / 100));
      pageAnchor = capture();
    } else {
      const distance = Math.max(0, paper.scrollHeight - window.innerHeight);
      window.scrollTo({top: distance * pct / 100, behavior:'instant'});
    }
    observer.observe(flow);
  }

  function progress() {
    if (paged && flow?.isConnected) {
      const {page, last} = metrics();
      return last ? Math.round(page / last * 100) : 100;
    }
    const distance = paper.scrollHeight - window.innerHeight;
    return distance > 0 ? Math.min(100, Math.round(window.scrollY / distance * 100)) : 100;
  }

  function turn(delta) {
    if (!paged || !flow?.isConnected) return false;
    const {page, last} = metrics();
    if (page + delta < 0 || page + delta > last) return false;
    goToPage(page + delta);
    pageAnchor = capture();
    onTurn();
    return true;
  }
  previous.onclick = () => turn(-1);
  next.onclick = () => turn(1);

  // Preserve an exact text-search match when opening it in paged mode.
  function revealMark(mark) {
    if (paged) {
      const element = mark.closest('p');
      const paragraph = Array.prototype.indexOf.call(element.parentNode.children, element);
      const range = document.createRange();
      range.selectNodeContents(element);
      range.setEndBefore(mark);
      place({paragraph, offset:sourceOffset(paragraph, range.toString().length)});
    } else mark.scrollIntoView({block:'center', behavior:'instant'});
  }

  const reflowPosition = () => paged && flow?.isConnected ? pageAnchor : capture();
  return {capture, characterNumber, sourceOffset, displayOffset, measuredAnchor, reflowPosition, place, turn,
    setMode, rendered, progress, revealMark};
}
