// A panel is a viewport onto the displayed image. Page history and bookmarks still use its original slot.
const mangaPanelGuide = (() => {
  let page = null;
  let previousMode = 'paged';
  const cache = new WeakMap();
  const size = new ResizeObserver(() => fit());

  function clear() {
    if (!page) return;
    publisherDialogue.clear();
    page.request.abort();
    size.disconnect();
    document.getElementById('guided-position').textContent = '';
    page.view.classList.remove('guided-crop');
    page = null;
  }

  function fit() {
    const box = page?.panels[page.index];
    if (!page) return;
    if (box || page.publisher) fitPageViewport(page.img, page.view, box || {x:0, y:0, w:1, h:1});
    if (page.publisher) publisherDialogue.draw(page, box);
  }

  function update(message) {
    fit();
    const status = page.view.querySelector('.page-ind');
    const label = '原第 ' + page.number + ' 页 · ' +
      (message || ((page.publisher ? '出版者 · ' : '') + '第 ' + (page.index + 1) + ' / ' + page.panels.length + ' 格'));
    if (status) status.textContent = label;
    document.getElementById('guided-position').textContent = label;
    syncReaderProgress();
    // Keep focus on the same physical edge when stepping with a keyboard.
    for (const zone of page.view.querySelectorAll('.page-zone')) {
      const step = mangaEdgeStep(settings.turn, zone.classList.contains('left') ? 'left' : 'right', page.rtl);
      zone.disabled = !canStep(step) && (step < 0 ? _pageIdx === 0 : _pageIdx === window._curImgs.length - 1);
    }
  }

  function canStep(delta) {
    if (!page) return false;
    const next = page.index + Math.sign(delta);
    return next >= 0 && next < page.panels.length;
  }

  function step(delta) {
    if (!canStep(delta)) return false;
    page.index += Math.sign(delta);
    update();
    return true;
  }

  function thumbnail(img) {
    const scale = Math.min(1, 960 / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    return new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', .9));
  }

  function validBox(box) {
    return box && [box.x, box.y, box.w, box.h].every(Number.isFinite) &&
      box.x >= 0 && box.y >= 0 && box.w > 0 && box.h > 0 &&
      box.x + box.w <= 1.000001 && box.y + box.h <= 1.000001;
  }

  async function display(img, view, imgs, index, gen, fromEnd) {
    clear();
    const src = img.currentSrc, rtl = !!imgs.rtl;
    const here = page = {img, view, rtl, number:imgs.pageNumbers?.[index] ?? index + 1,
      request:new AbortController(), panels:[], index:0};
    const current = () => here === page && img.isConnected && img.currentSrc === src &&
      gen === _curGen && index === _pageIdx && settings.mode === 'guided';
    if (imgs.acbf) {
      here.publisher = true;
      const leaf = imgs[index];
      here.authored = leaf?.joined_first || leaf?.scan_side ? null : imgs.acbf.pages?.[here.number];
      here.panels = publisherDialogue.frames(here.authored);
      here.index = fromEnd && here.panels.length ? here.panels.length - 1 : 0;
      publisherDialogue.attach(imgs.acbf);
      size.observe(view);
      update(here.panels.length ? '' : '本页没有可用的出版者分镜，显示整页');
      return;
    }
    update('正在识别画格');
    const timeout = setTimeout(() => here.request.abort(), 15000);
    try {
      const saved = cache.get(img);
      let panels;
      if (saved?.src === src && saved.rtl === rtl) {
        panels = saved.panels;
      } else {
        const blob = await thumbnail(img);
        if (!current()) return;
        if (!blob || blob.size > 2 * 1024 * 1024) throw Error();
        const direction = rtl ? 'rtl' : 'ltr';
        const res = await fetch('/api/manga/panels?direction=' + direction, {
          method:'POST', body:blob, headers:{'Content-Type':blob.type}, signal:here.request.signal
        });
        if (!res.ok) throw Error();
        const data = await res.json();
        if (!current()) return;
        if (!data.ok || data.direction !== direction || !Array.isArray(data.panels) ||
            !data.panels.every(validBox)) throw Error();
        panels = data.panels;
        cache.set(img, {src, rtl, panels});
      }
      here.panels = panels;
      here.index = fromEnd && panels.length ? panels.length - 1 : 0;
      size.observe(view);
      update(panels.length ? '' : '未识别到分镜，显示整页');
    } catch (error) {
      if (current()) update(error.name === 'SecurityError' ?
        '此图不允许读取像素，显示整页' : '分镜暂不可用，显示整页');
    } finally {
      clearTimeout(timeout);
    }
  }

  function switchMode(enable, wholePageMode = previousMode) {
    if (enable && (loading || !_curChId || !window._curImgs?.length)) return;
    if (enable) previousMode = settings.mode;
    clear();
    document.body.toggleAttribute('data-guided', enable);
    document.getElementById('guided-tools').hidden = !enable;
    mangaStripHint.switchLayout(enable ? 'guided' : wholePageMode);
    for (const [id, prefix] of [['reader-prev-page', '上一'], ['reader-next-page', '下一']]) {
      const button = document.getElementById(id);
      button.textContent = button.title = prefix + (enable ? '格' : '页');
    }
    if (document.getElementById('settings-panel').classList.contains('show')) toggleSettings();
  }

  return {clear, display, switchMode, canStep, step};
})();
