// The running session belongs to this rendering of this chapter only.
(() => {
  const toggle = document.getElementById('auto-read-toggle');
  const status = document.getElementById('auto-read-status');
  const speed = document.getElementById('auto-scroll-speed');
  const interval = document.getElementById('auto-page-interval');
  for (const [control, key] of [[speed, 'autoScrollSpeed'], [interval, 'autoPageInterval']]) {
    if (Array.from(control.options).some(option => option.value === settings[key])) {
      control.value = settings[key];
    }
    control.addEventListener('change', () => {
      settings[key] = control.value;
      saveSettings();
    });
  }

  let running = false;
  let generation;
  let frame, timer;
  function stop(message = '') {
    if (status.textContent !== message) status.textContent = message;
    if (!running) return;
    running = false;
    cancelAnimationFrame(frame);
    clearTimeout(timer);
    toggle.setAttribute('aria-pressed', 'false');
    toggle.textContent = '自动阅读';
  }

  const top = document.getElementById('reader-top');
  const settingsPanel = document.getElementById('settings-panel');
  const toc = document.getElementById('toc-panel');
  const marks = document.getElementById('manga-page-marks');
  function overlayOpen() {
    return settingsPanel.classList.contains('show') || toc.classList.contains('show') || marks.open;
  }
  function canAdvance() {
    if (!running) return false;
    if (document.hidden || loading || !_curChId || generation !== _curGen) {
      stop();
      return false;
    }
    return true;
  }
  function atEnd() {
    if (settings.mode === 'scroll') {
      return scrollY + innerHeight >= document.documentElement.scrollHeight - 1;
    }
    const {current, total} = readerProgressState();
    return current >= total;
  }
  function endMessage() {
    const imgs = window._curImgs;
    return imgs.partialLocal || (!imgs.some(e => e.joined_first) && imgs.pageNumbers?.at(-1) > imgs.length) ? '已到本地可读末页' : '已到章末';
  }
  function nextScreen() {
    if (!canAdvance()) return;
    if (!Array.from(document.querySelectorAll('.page-view .page-img')).every(img => img.naturalWidth > 0)) {
      stop('当前页尚未载入');
      return;
    }
    if (!atEnd()) flipPage(1);
    if (atEnd()) stop(endMessage());
    else timer = setTimeout(nextScreen, Number(interval.value) * 1000);
  }

  function startScrolling() {
    // A completed restore may still have a late layout correction pending.
    _userMoved = true;
    let previous = performance.now(), remainder = 0;
    const rate = Number(speed.value);
    function step(now) {
      if (!canAdvance()) return;
      // Carry fractional pixels across frames and discard time lost to stalls.
      const distance = remainder + Math.max(0, Math.min(now - previous, 100)) * rate / 1000;
      previous = now;
      const pixels = Math.floor(distance);
      remainder = distance - pixels;
      if (pixels) window.scrollBy({top:pixels, behavior:'instant'});
      if (atEnd()) stop(endMessage());
      else frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
  }

  toggle.addEventListener('click', event => {
    if (running) { stop(); return; }
    if (document.hidden || overlayOpen()) return;
    const seeking = settings.mode === 'scroll' && _pendingScrollSeek?.gen === _curGen && !_userMoved;
    if (loading || !_curChId || !window._curImgs?.length || seeking) {
      status.textContent = '当前页尚未就绪';
      return;
    }
    if (atEnd()) { status.textContent = endMessage(); return; }
    generation = _curGen;
    running = true;
    status.textContent = '';
    toggle.setAttribute('aria-pressed', 'true');
    toggle.textContent = '停止自动阅读';
    window.hideReaderControls();
    // Pointer users keep the canvas navigation keys. Keyboard users retain the
    // focused native button so Space or Enter can stop the same control.
    if (event.detail > 0) toggle.blur();
    if (settings.mode === 'scroll') startScrolling();
    else timer = setTimeout(nextScreen, Number(interval.value) * 1000);
  });

  function interrupt(event) {
    if (event.target !== toggle) stop();
  }
  for (const name of ['pointerdown', 'touchstart', 'click', 'focusin', 'input', 'change']) {
    document.addEventListener(name, interrupt, {capture:true, passive:true});
  }
  window.addEventListener('wheel', () => stop(), {capture:true, passive:true});
  document.addEventListener('keydown', event => {
    if (event.target === toggle && (event.key === ' ' || event.key === 'Enter')) {
      if (event.repeat) event.preventDefault();
      return;
    }
    stop();
  }, true);
  const overlays = new MutationObserver(() => {
    if (running && (overlayOpen() || !top.classList.contains('hidden'))) stop();
  });
  for (const element of [top, settingsPanel, toc, marks]) {
    overlays.observe(element, {attributes:true, attributeFilter:['class', 'open']});
  }
  // Chapter loads and layout changes replace the stage's direct children.
  // Individual automatic turns only replace the contents of its page view.
  const chapterChange = new MutationObserver(() => stop());
  chapterChange.observe(document.getElementById('stage'), {childList:true});
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
  document.addEventListener('freeze', () => stop());
  document.addEventListener('resume', () => stop());
  for (const name of ['pagehide', 'beforeunload', 'blur', 'resize']) {
    window.addEventListener(name, () => stop());
  }
})();
