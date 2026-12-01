(() => {
  const stage = document.getElementById('stage');
  const toggle = document.getElementById('magnifier-toggle');
  const lens = document.getElementById('reader-lens');
  const canvas = lens.querySelector('canvas');
  const scale = 2.5;
  const holdMs = 350;
  let listeners, press, holdTimer, consumeClick = false;

  // A page-zone button can be above either leaf in a spread. Use the painted
  // image under the point, including the centered object-fit:contain inset.
  function imageBounds(img) {
    const box = img.getBoundingClientRect();
    const ratio = Math.min(box.width / img.naturalWidth, box.height / img.naturalHeight);
    const width = img.naturalWidth * ratio, height = img.naturalHeight * ratio;
    return {left:box.left + (box.width - width) / 2, top:box.top + (box.height - height) / 2,
      width, height, ratio};
  }
  function imageAt(x, y) {
    const img = document.elementsFromPoint(x, y).find(el => el.matches('#stage .page-img, #stage .img-wrap img'));
    if (!img?.naturalWidth || !img.complete) return null;
    const b = imageBounds(img);
    return x >= b.left && x < b.left + b.width && y >= b.top && y < b.top + b.height ? img : null;
  }
  const clamp = (n, low, high) => Math.max(low, Math.min(n, high));
  function draw(x, y) {
    const img = imageAt(x, y) || press.img;
    press.img = img;
    const b = imageBounds(img);
    if (!b.ratio) { finish(); return; }
    lens.hidden = false;
    const viewport = window.visualViewport;
    const vx = viewport?.offsetLeft || 0, vy = viewport?.offsetTop || 0;
    const width = viewport?.width ?? innerWidth, height = viewport?.height ?? innerHeight;
    lens.style.maxWidth = Math.max(1, Math.min(width, height) - 12) + 'px';
    const size = canvas.getBoundingClientRect().width;
    const pixels = Math.round(size * devicePixelRatio);
    if (canvas.width !== pixels || canvas.height !== pixels) canvas.width = canvas.height = pixels;
    const side = size / (scale * b.ratio);
    const sx = clamp((x - b.left) / b.ratio, 0, img.naturalWidth - 1);
    const sy = clamp((y - b.top) / b.ratio, 0, img.naturalHeight - 1);
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, pixels, pixels);
    ctx.drawImage(img, sx - side / 2, sy - side / 2, side, side, 0, 0, pixels, pixels);
    const left = clamp(x - size / 2, vx + 6, vx + width - size - 6);
    const top = clamp(y - vy >= size + 24 ? y - size - 18 : y + 18, vy + 6, vy + height - size - 6);
    lens.style.transform = 'translate(' + left + 'px,' + top + 'px)';
  }
  function activate(x, y) {
    clearTimeout(holdTimer);
    if (!press?.img.isConnected) { finish(); return; }
    consumeClick = true;
    if (press.pointerId != null) stage.setPointerCapture(press.pointerId);
    draw(x, y);
  }
  function finish() {
    clearTimeout(holdTimer);
    const id = press?.pointerId;
    press = null;
    lens.hidden = true;
    if (id != null && stage.hasPointerCapture(id)) stage.releasePointerCapture(id);
  }
  const pageChanges = new MutationObserver(() => {
    if (press && !press.img.isConnected) finish();
  });
  function begin(x, y, pointerId, timeStamp) {
    finish();
    consumeClick = false;
    const img = imageAt(x, y);
    if (!img) return;
    press = {img, x, y, pointerId, holdAt:timeStamp + holdMs};
    holdTimer = setTimeout(() => activate(x, y), holdMs);
  }
  function moved(x, y) {
    return Math.hypot(x - press.x, y - press.y) >= 6;
  }
  function enable() {
    listeners = new AbortController();
    const {signal} = listeners;
    stage.addEventListener('pointerdown', e => {
      if (e.isPrimary && e.pointerType !== 'touch' && e.button === 0) begin(e.clientX, e.clientY, e.pointerId, e.timeStamp);
    }, {signal});
    window.addEventListener('pointermove', e => {
      if (press?.pointerId !== e.pointerId) return;
      if (!(e.buttons & 1)) { finish(); return; }
      if (!lens.hidden) draw(e.clientX, e.clientY);
      else if (moved(e.clientX, e.clientY)) activate(e.clientX, e.clientY);
    }, {signal});
    for (const type of ['pointerup', 'pointercancel']) {
      window.addEventListener(type, e => { if (press?.pointerId === e.pointerId) finish(); }, {signal});
    }
    stage.addEventListener('lostpointercapture', e => {
      if (e.target === stage && e.pointerId === press?.pointerId) finish();
    }, {signal});
    // Keep native panning and pinch zoom available. Only cancel the first
    // touchmove if the hold has already opened the lens.
    window.addEventListener('touchstart', e => {
      if (e.touches.length !== 1) { finish(); consumeClick = false; return; }
      if (stage.contains(e.target)) begin(e.touches[0].clientX, e.touches[0].clientY, null, e.timeStamp);
    }, {signal, passive:true, capture:true});
    stage.addEventListener('touchmove', e => {
      if (!press || press.pointerId !== null) return;
      const t = e.touches[0];
      // A queued move may have been sampled before the hold even if its
      // timer has already drawn the lens. Let the browser take that swipe.
      if (lens.hidden || e.timeStamp < press.holdAt) {
        if (moved(t.clientX, t.clientY)) {
          finish();
          consumeClick = false;
        }
      } else if (e.cancelable) {
        e.preventDefault();
        draw(t.clientX, t.clientY);
      } else finish();
    }, {signal, passive:false});
    stage.addEventListener('touchend', e => {
      if (consumeClick && !e.touches.length) {
        e.preventDefault();
        e.stopPropagation(); // The paged view also recognizes horizontal swipes.
      }
      finish();
    }, {signal, capture:true, passive:false});
    stage.addEventListener('click', e => {
      if (consumeClick && e.detail > 0) {
        e.preventDefault();
        e.stopPropagation();
        consumeClick = false;
      }
    }, {signal, capture:true});
    for (const type of ['contextmenu', 'dragstart']) {
      stage.addEventListener(type, e => { if (press) e.preventDefault(); }, {signal});
    }
    for (const type of ['touchcancel', 'blur', 'pagehide', 'resize', 'scroll']) {
      window.addEventListener(type, finish, {signal, passive:true});
    }
    document.addEventListener('visibilitychange', finish, {signal});
    pageChanges.observe(stage, {childList:true, subtree:true});
  }
  toggle.addEventListener('click', e => {
    const enabled = stage.toggleAttribute('data-magnifier');
    toggle.setAttribute('aria-pressed', String(enabled));
    toggle.classList.toggle('active', enabled);
    if (enabled) enable();
    else {
      listeners.abort();
      pageChanges.disconnect();
      finish();
      consumeClick = false;
    }
    toggleSettings();
    if (e.detail === 0) document.getElementById('settings-btn').focus();
  });
})();
