// Visibility belongs to the displayed chapter. Loading, errors and catalog screens keep their controls.
(() => {
  const paper = document.querySelector('#paper');
  const opener = document.querySelector('#reveal-reader-tools');
  const body = document.body;
  const bars = '.novel-reader-header,.mobile-bar,.reader-nav,#reader-pages,#speech-open,#m-settings,#chapter-seek';
  const readingControls = bars + ',.reader-side,#novel-guide,.reader-tools';
  const panels = 'dialog[open],#m-sheet.open,.reader-side.open';
  let flow = null, idle, pending, press, usingBar = false;
  let previousTap = 0;

  function hidden(value) {
    body.toggleAttribute('data-novel-tools-hidden', value);
    opener.hidden = !value;
  }
  function protectedFocus() {
    const el = document.activeElement;
    return el?.closest(readingControls) && el.matches(':focus-visible,input:not([type=range]),textarea,select');
  }
  function schedule() {
    clearTimeout(idle);
    if (!flow || opener.hidden === false || usingBar || protectedFocus() || document.querySelector(panels)) return;
    idle = setTimeout(() => {
      if (!protectedFocus() && !usingBar && !document.querySelector(panels)) hidden(true);
    }, 4000);
  }
  function reveal() {
    hidden(false);
    schedule();
  }
  opener.addEventListener('click', () => {
    reveal();
    document.querySelector('#work-parent').focus({preventScroll:true});
  });
  function sync() {
    const current = paper.querySelector('.reader-flow:has(.body > p)');
    if (current !== flow) {
      clearTimeout(pending);
      press = null;
      const entering = !flow;
      flow = current;
      body.toggleAttribute('data-novel-reading', !!flow);
      if (!flow || document.querySelector(panels)) reveal();
      else if (entering && !protectedFocus()) hidden(true);
      schedule();
    }
  }
  new MutationObserver(sync).observe(paper, {childList:true});
  sync();
  const panelsChanged = new MutationObserver(() => {
    if (flow && document.querySelector(panels)) reveal();
    else schedule();
  });
  for (const panel of document.querySelectorAll('dialog,#m-sheet,.reader-side')) {
    panelsChanged.observe(panel, {attributes:true, attributeFilter:['open','class']});
  }

  const insideCenter = (x, y) => {
    const v = window.visualViewport;
    const w = v?.width ?? innerWidth, h = v?.height ?? innerHeight;
    const cap = w >= 600 ? 48 : Infinity;
    return Math.abs(x - (v?.offsetLeft || 0) - w / 2) <= Math.min(w * .11, cap) &&
      Math.abs(y - (v?.offsetTop || 0) - h / 2) <= Math.min(h * .07, cap);
  };
  function cancelTap() {
    clearTimeout(pending);
    press = null;
  }
  document.addEventListener('pointerdown', event => {
    cancelTap();
    usingBar = !!event.target.closest(readingControls);
    schedule();
    if (!flow || !paper.contains(event.target) || !event.isPrimary || event.button !== 0 ||
        !insideCenter(event.clientX, event.clientY) || !getSelection().isCollapsed ||
        event.target.closest('a,button,input,textarea,select,summary,[role=button],[contenteditable=true]') ||
        document.querySelector(panels)) return;
    press = {id:event.pointerId, x:event.clientX, y:event.clientY, start:event.timeStamp};
  }, {passive:true});
  document.addEventListener('pointermove', event => {
    if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 7) cancelTap();
  }, {passive:true});
  document.addEventListener('pointerup', event => {
    usingBar = false;
    schedule();
    const tap = press;
    press = null;
    if (!tap || tap.id !== event.pointerId || event.timeStamp - tap.start > 330 ||
        !paper.contains(event.target) || !insideCenter(event.clientX, event.clientY)) return;
    const doubleTap = previousTap && event.timeStamp - previousTap < 260;
    previousTap = event.timeStamp;
    if (doubleTap) return;
    pending = setTimeout(() => {
      if (getSelection().isCollapsed && !document.querySelector(panels)) {
        if (opener.hidden) hidden(true);
        else reveal();
      }
    }, 260);
  }, {passive:true});
  document.addEventListener('pointercancel', () => { usingBar = false; cancelTap(); schedule(); });
  document.addEventListener('selectionchange', () => { if (!getSelection().isCollapsed) cancelTap(); });
  for (const name of ['contextmenu','dblclick','dragstart','wheel']) paper.addEventListener(name, cancelTap, {passive:true});
  window.addEventListener('scroll', () => { cancelTap(); schedule(); }, {passive:true});
  window.visualViewport?.addEventListener('resize', cancelTap);
  window.visualViewport?.addEventListener('scroll', cancelTap);
  window.addEventListener('blur', () => { usingBar = false; cancelTap(); schedule(); });
  document.addEventListener('focusin', schedule);
  document.addEventListener('focusout', () => queueMicrotask(schedule));
})();
