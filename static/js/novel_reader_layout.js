// Reading positions refer to the rendered heading (-1) or paragraph, plus a
// character on the first visible line. Page numbers and document heights change
// when fonts, margins or the viewport change.
function bindNovelReaderLayout(onTurn, projectionAt) {
  const paper = document.querySelector('#paper');
  const controls = document.querySelector('#reader-pages');
  const previous = controls.querySelector('[data-turn="-1"]');
  const next = controls.querySelector('[data-turn="1"]');
  const counter = controls.querySelector('output');
  let paged = false;
  let flow = null;
  let pageAnchor = null;
  let scrollMark = null, markLayoutWidth = 0, markLayoutHeight = 0;

  function edge() {
    const bar = document.querySelector('.topbar');
    const guide = document.querySelector('#novel-guide');
    const toolbarHeight = guide?.offsetHeight || 0;
    return toolbarHeight + (getComputedStyle(bar).position === 'sticky' ? Math.max(0, bar.getBoundingClientRect().bottom) : 0);
  }

  function paragraphAt(index) {
    return index === -1 ? flow?.querySelector('h1') : flow?.querySelector('.body')?.children[index];
  }

  // A long display name can wrap onto a new line or page. While that same
  // projection is on screen, keep the precise visual character for navigation.
  // History, bookmarks and citations receive only the source offset.
  const visualPositions = new WeakMap();
  function anchorAt(paragraph, display, inset) {
    const projection = projectionAt(paragraph);
    const offset = projection.sourceOffset(display);
    const anchor = {paragraph, offset, inset};
    if (projection.displayOffset(offset) !== display) visualPositions.set(anchor, {projection, display});
    return anchor;
  }
  function visualOffset(anchor) {
    if (anchor.offset == null) return anchor.offset;
    const projection = projectionAt(anchor.paragraph);
    const visual = visualPositions.get(anchor);
    return visual?.projection === projection ? visual.display : projection.displayOffset(anchor.offset);
  }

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
        return anchorAt(paragraph, base + offset, paged ? 0 : rect.top - top);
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
    const text = projectionAt(paragraph).raw;
    // Readers count Unicode characters. DOM Range offsets use UTF-16 units.
    return Array.from(text.slice(0, offset)).length + 1;
  }

  function measuredAnchor(anchor) {
    const {paragraph, offset, fraction} = anchor;
    const rect = rectFor(paragraphAt(paragraph), visualOffset(anchor));
    return {paragraph, offset, fraction,
      inset: paged ? 0 : rect.top + (fraction || 0) * rect.height - edge()};
  }

  function place(anchor, focus = false) {
    const element = paragraphAt(anchor.paragraph);
    if (!element) return;
    const rect = rectFor(element, visualOffset(anchor));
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
    if (paged) releaseScrollMark();
    paper.classList.toggle('paged', paged);
    controls.hidden = !flow?.isConnected;
    if (paged && flow?.isConnected) window.scrollTo({top:0, behavior:'instant'});
  }

  function reflowPage() {
    if (paged && flow?.isConnected && pageAnchor) place(pageAnchor);
  }
  function markInView() {
    const rect = scrollMark.getBoundingClientRect();
    return rect.bottom > edge() && rect.top < innerHeight;
  }
  const observer = new ResizeObserver(() => {
    if (paged) return reflowPage();
    if (!scrollMark?.isConnected) return;
    markLayoutWidth = flow.clientWidth;
    markLayoutHeight = flow.clientHeight;
    if (!markInView()) scrollMark.scrollIntoView({block:'center', behavior:'instant'});
  });
  function releaseScrollMark() {
    if (!scrollMark) return;
    scrollMark = null;
    window.removeEventListener('scroll', releaseIfOffscreen);
  }
  function releaseIfOffscreen() {
    // Resizing a long paragraph can also dispatch scroll before ResizeObserver.
    // Release the boundary when the reader scrolls away at the same layout size.
    if (!scrollMark?.isConnected || (flow.clientWidth === markLayoutWidth &&
        flow.clientHeight === markLayoutHeight && !markInView())) releaseScrollMark();
  }
  // Loading a previously unsized illustration can change column breaks
  // without changing the flow container's dimensions.
  paper.addEventListener('load', event => { if (event.target.tagName === 'IMG') reflowPage(); }, true);

  function scrollDistance() {
    const last = flow?.querySelector('.body')?.lastElementChild || flow?.querySelector('h1');
    if (!last) return 0;
    const dock = document.getElementById('chapter-dock');
    // Keep the last line above the dock on release and on a saved 100% resume.
    const tail = last.getBoundingClientRect().bottom + scrollY + dock.offsetHeight + 4 - innerHeight;
    return Math.max(0, Math.min(document.scrollingElement.scrollHeight - innerHeight,
      Math.max(paper.scrollHeight - innerHeight, tail)));
  }

  function rendered(pct) {
    observer.disconnect();
    releaseScrollMark();
    flow = paper.querySelector('.reader-flow');
    document.getElementById('chapter-dock').hidden = false;
    controls.hidden = false;
    if (paged) {
      window.scrollTo({top:0, behavior:'instant'});
      goToPage(Math.round(metrics().last * pct / 100));
      pageAnchor = capture();
    } else {
      const distance = scrollDistance();
      window.scrollTo({top: distance * pct / 100, behavior:'instant'});
    }
    observer.observe(flow);
  }

  function progress() {
    if (paged && flow?.isConnected) {
      const {page, last} = metrics();
      return last ? Math.round(page / last * 100) : 100;
    }
    const distance = scrollDistance();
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
  // Use the same percentage scale as chapter resume. A paged slider operates on
  // actual CSS columns, including multiple columns occupied by one paragraph.
  function seekState() {
    if (!flow?.isConnected) return null;
    if (paged) {
      const {page, last} = metrics();
      return {flow, paged, min:1, max:last + 1, value:page + 1, atStart:page === 0, atEnd:page === last};
    }
    const distance = scrollDistance();
    return {flow, paged, min:distance > 0 ? 0 : 100, max:100, value:progress(),
      atStart:scrollY <= 0 || !distance, atEnd:scrollY >= distance - 1};
  }

  function paragraphAtSeek(value) {
    const paras = flow.querySelector('.body').children;
    const {left} = flow.getBoundingClientRect();
    const limit = paged ? left - flow.scrollLeft + (value - 1) * metrics().stride :
      edge() - scrollY + scrollDistance() * value / 100;
    function before(element) {
      const rects = element.getClientRects();
      const rect = rects[rects.length - 1];
      return paged ? rect.right <= limit + .5 : rect.bottom <= limit;
    }
    if (!before(paragraphAt(-1))) return -1;
    return Math.min(paras.length - 1, firstAfter(paras.length, i => before(paras[i])));
  }
  function seek(value) {
    if (!flow?.isConnected) return;
    if (paged) {
      goToPage(value - 1);
      pageAnchor = capture();
      return true;
    } else {
      releaseScrollMark();
      window.scrollTo({top:scrollDistance() * value / 100, behavior:'instant'});
      // The regular scroll listener saves the settled position.
    }
  }
  function stepScreen(delta) {
    if (paged) { turn(delta); return; }
    const distance = scrollDistance();
    window.scrollTo({top:Math.max(0, Math.min(distance, scrollY + delta * innerHeight * .8)), behavior:'instant'});
  }
  previous.onclick = () => stepScreen(-1);
  next.onclick = () => stepScreen(1);

  // Preserve an exact text-search match when opening it in paged mode.
  function revealMark(mark, keepOnResize = false) {
    if (paged) {
      const element = mark.closest('p');
      const paragraph = Array.prototype.indexOf.call(element.parentNode.children, element);
      const range = document.createRange();
      range.selectNodeContents(element);
      range.setEndBefore(mark);
      place(anchorAt(paragraph, range.toString().length));
    } else {
      releaseScrollMark();
      if (keepOnResize) {
        scrollMark = mark;
        markLayoutWidth = flow.clientWidth;
        markLayoutHeight = flow.clientHeight;
        window.addEventListener('scroll', releaseIfOffscreen, {passive:true});
      }
      mark.scrollIntoView({block:'center', behavior:'instant'});
    }
  }

  const reflowPosition = () => paged && flow?.isConnected ? pageAnchor : capture();
  return {capture, characterNumber, anchorAt, visualOffset, measuredAnchor, reflowPosition, place, turn,
    setMode, rendered, progress, revealMark, seekState, paragraphAtSeek, seek};
}
