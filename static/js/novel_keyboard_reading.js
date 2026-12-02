// Keyboard positions use the same original UTF-16 boundaries as readerLayout.
// The annotation editor reads the native Selection and validates its source.
function bindNovelKeyboardReading({layout, guide, projectionAt, closeToc, navigation, chapter, pageLabel}) {
  const paper = document.querySelector('#paper');
  const help = document.querySelector('#keyboard-reading-help');
  const caret = document.querySelector('#keyboard-reading-caret');
  const dialogs = [...document.querySelectorAll('#novel-annotations,#word-dictionary')];
  const report = document.querySelector('#keyboard-reading-position');
  let announcement = 0;
  let body, anchor, head, focused, noteNavigation, frame;

  function canRead(index) {
    const p = body?.children[index];
    return Boolean(p?.firstChild && !p.hasAttribute('data-unavailable-image') && !p.querySelector('img'));
  }
  function adjacent(index, direction, extending) {
    for (let i = index + direction; i >= 0 && i < body.children.length; i += direction) {
      if (canRead(i)) return i;
      if (extending) {
        toast('选区不能跨过插图，请在另一侧重新选文。');
        break;
      }
    }
    return null;
  }
  function dom(point) {
    const projection = projectionAt(point.paragraph);
    const offset = projection.displayOffset(point.offset);
    return novelTextPoint(body.children[point.paragraph], offset, offset < projection.text.length);
  }
  function cursorRect(point = head) {
    const range = document.createRange();
    range.setStart(...dom(point));
    range.collapse(true);
    // At a soft column break Chrome reports the end of the preceding line
    // and the start of the next. The following character belongs to the latter.
    const rects = range.getClientRects();
    return rects[rects.length - 1] || range.getBoundingClientRect();
  }
  function toolbarBottom() {
    return Math.max(0, document.querySelector('.novel-reader-header').getBoundingClientRect().bottom,
      document.querySelector('#novel-guide').getBoundingClientRect().bottom);
  }
  function visible(rect) {
    const clip = body.parentElement.getBoundingClientRect();
    const top = Math.max(clip.top, toolbarBottom());
    const bottom = Math.min(innerHeight, clip.bottom, document.querySelector('#chapter-dock').getBoundingClientRect().top);
    return rect.height && rect.left >= clip.left - 1 && rect.left <= clip.right + 1 &&
      rect.top >= top && rect.bottom <= bottom;
  }
  function samePosition(a, b) { return a.paragraph === b.paragraph && a.offset === b.offset; }

  function drawCaret() {
    frame = 0;
    caret.hidden = true;
    if (!body?.isConnected || focused !== document.activeElement) return;
    const r = cursorRect();
    if (!visible(r)) return;
    const hint = help.getBoundingClientRect();
    if (r.bottom > hint.top && r.top < hint.bottom) {
      // A paged column cannot scroll vertically to uncover its last lines.
      // Move the instructions, leaving both the column and selection in place.
      if (help.style.top) help.removeAttribute('style');
      else Object.assign(help.style, {top:toolbarBottom() + 4 + 'px', bottom:'auto'});
    }
    if (!samePosition(anchor, head)) return;
    Object.assign(caret.style, {left:r.left + 'px', top:r.top + 'px', height:r.height + 'px'});
    caret.hidden = false;
  }
  function scheduleCaret() {
    if (body && !frame) frame = requestAnimationFrame(drawCaret);
  }
  function release() {
    ++announcement;
    report.textContent = '';
    focused?.removeAttribute('aria-describedby');
    body = focused = head = anchor = null;
    noteNavigation = undefined;
    help.hidden = caret.hidden = true;
    help.removeAttribute('style');
  }
  function present() {
    const p = body.children[head.paragraph];
    if (focused !== p) focused?.removeAttribute('aria-describedby');
    focused = p;
    help.hidden = false;
    p.tabIndex = -1;
    p.setAttribute('aria-describedby', help.id);
    if (p !== document.activeElement) p.focus({preventScroll:true});
    getSelection().setBaseAndExtent(...dom(anchor), ...dom(head));

    // At paragraph end the layout needs the final glyph, not the empty
    // boundary after it (which can be several columns from the paragraph start).
    const projection = projectionAt(head.paragraph);
    const shown = projection.displayOffset(head.offset);
    const last = projection.text.length - 1;
    const target = layout.anchorAt(head.paragraph, Math.min(shown, last));
    if (paper.classList.contains('paged') || !visible(cursorRect())) layout.place(target);
    guide.follow(target);
    drawCaret();
  }

  function enter() {
    closeToc();
    let position = layout.capture();
    body = paper.querySelector('.reader-flow > .body');
    if (!body || !position) { release(); return; }
    const guided = guide.position();
    if (guided && canRead(guided.paragraph) && visible(cursorRect(guided))) position = guided;
    let paragraph = position.paragraph;
    if (!canRead(paragraph)) paragraph = adjacent(paragraph, 1, false) ?? adjacent(paragraph, -1, false);
    if (paragraph == null) { release(); toast('本章没有可选择的正文文字。'); return; }
    head = anchor = {paragraph, offset:paragraph === position.paragraph ? position.offset || 0 : 0};
    present();
  }

  function step(key, extend) {
    const direction = ['ArrowLeft', 'ArrowUp'].includes(key) ? -1 : 1;
    const horizontal = key === 'ArrowLeft' || key === 'ArrowRight';
    let {paragraph, offset} = head;
    const projection = projectionAt(paragraph);
    if (horizontal && !extend && !samePosition(anchor, head)) {
      const order = head.paragraph - anchor.paragraph || head.offset - anchor.offset;
      if (direction * order < 0) ({paragraph, offset} = anchor);
    } else if (key === 'Home' || key === 'End') {
      offset = key === 'Home' ? 0 : projection.raw.length;
    } else if (horizontal && (direction < 0 ? offset > 0 : offset < projection.raw.length)) {
      const shown = projection.displayOffset(offset);
      const width = direction < 0 ? (/[\uDC00-\uDFFF]/.test(projection.text[shown - 1]) ? 2 : 1)
        : (projection.text.codePointAt(shown) > 0xffff ? 2 : 1);
      offset = projection.sourceOffset(shown + direction * width, direction > 0);
    } else {
      const next = adjacent(paragraph, direction, extend);
      if (next == null) return;
      paragraph = next;
      offset = horizontal && direction < 0 ? projectionAt(next).raw.length : 0;
    }
    head = {paragraph, offset};
    if (!extend) anchor = head;
    present();
  }

  for (const button of document.querySelectorAll('[data-keyboard-read]')) button.addEventListener('click', enter);
  paper.addEventListener('keydown', event => {
    if (body?.isConnected && event.target === focused && !event.defaultPrevented && !event.repeat &&
        !event.isComposing && event.altKey && event.shiftKey && !event.metaKey && !event.ctrlKey && event.code === 'KeyI') {
      event.preventDefault();
      const current = chapter(), source = head, ticket = ++announcement;
      if (!current?.downloaded || !source) return;
      report.textContent = '';
      pageLabel(current, source.paragraph).then(label => {
        requestAnimationFrame(() => {
          if (announcement !== ticket || chapter() !== current || head !== source || document.activeElement !== focused) return;
          report.textContent = [current.name, label && '纸书第 ' + label + ' 页',
            '第 ' + (source.paragraph + 1) + ' 段'].filter(Boolean).join('，');
        });
      });
      return;
    }
    if (!body?.isConnected || event.target !== focused || event.defaultPrevented || event.isComposing ||
        event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      getSelection().collapse(...dom(head));
      release();  // Paragraph retains focus. The reader's ordinary shortcuts resume.
    } else if (['Home','End','ArrowLeft','ArrowRight','ArrowDown','ArrowUp'].includes(event.key)) {
      event.preventDefault();
      step(event.key, event.shiftKey);
    }
  });
  // Only a dialog opened from our focused paragraph can resume this selection.
  // A successful "回到原文" owns its new position and chapter.
  for (const dialog of dialogs) {
    dialog.addEventListener('beforetoggle', e => {
      if (e.newState === 'open' && focused && document.activeElement === focused) {
        noteNavigation = navigation();
        help.hidden = caret.hidden = true;
      }
    });
    dialog.addEventListener('close', () => {
      if (dialog.open || noteNavigation === undefined) return;
      if (body?.isConnected && noteNavigation === navigation() &&
          (document.activeElement === focused || document.activeElement === document.body)) present();
      else release();
      noteNavigation = undefined;
    });
  }
  document.addEventListener('focusin', e => {
    if (body && e.target !== focused && !dialogs.some(dialog => dialog.contains(e.target))) release();
  });
  paper.addEventListener('pointerdown', () => { if (body) release(); });
  new MutationObserver(() => { if (body && !body.isConnected) release(); }).observe(paper, {childList:true});
  window.addEventListener('resize', scheduleCaret);
  document.addEventListener('scroll', scheduleCaret, true);
}
