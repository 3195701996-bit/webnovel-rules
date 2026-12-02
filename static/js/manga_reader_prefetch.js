// The range is half-open and indexes the chapter's ordered image list. A spread
// containing two originals consumes two visible slots before lookahead begins.
function visibleMangaPages(wraps) {
  let first = 0, high = wraps.length;
  while (first < high) {
    const mid = Math.floor((first + high) / 2);
    if (wraps[mid].getBoundingClientRect().bottom <= 0) first = mid + 1;
    else high = mid;
  }
  let end = first;
  while (end < wraps.length && wraps[end].getBoundingClientRect().top < window.innerHeight) end++;
  return [first, end];
}

const readerPageWindow = (() => {
  const ahead = new Map();
  const visible = new Map();
  let plan = null, frame = 0;

  function schedule() {
    if (plan && !frame) frame = requestAnimationFrame(() => { frame = 0; refresh(); });
  }

  function discard(img) {
    img.onload = img.onerror = null;
    img.removeAttribute('src');
    img.remove();
    // A seek can be waiting for a visible predecessor whose layout has just
    // moved it outside the viewport. Release that wait after reconciliation.
    for (const done of (img._mountWaiters || []).splice(0)) queueMicrotask(done);
  }

  function refresh() {
    if (!plan) return [0, 0];
    const {images, range, mount, mounted} = plan;
    const [first, end] = range();
    const limit = first < end ? Math.min(images.length, end + settings.prefetchPages) : end;
    for (const [index, img] of visible) {
      if (index >= first && index < end) continue;
      visible.delete(index);
      // Keep finished scroll pages in place so a backward scroll/seek retains
      // their decoded image and real height. Drop unfinished requests/retries.
      if (!img.naturalWidth && !img.dataset.mountSettled) discard(img);
    }
    for (const [index, img] of ahead) {
      if (index >= first && index < limit) continue;
      ahead.delete(index);
      discard(img);
    }
    if (mount) {
      for (let i = first; i < end; i++) {
        const existing = mounted(i);
        if (existing) visible.set(i, existing);
        else mount(i);
      }
    }

    // Wait for the visible originals before spending either speculative slot.
    if ([...visible.values()].some(img => !img.complete)) return [first, end];
    let loading = [...ahead.values()].filter(img => !img.complete).length;
    for (let i = end; i < limit && loading < 2; i++) {
      if (ahead.has(i) || mounted?.(i)) continue;
      const item = images[i];
      const url = typeof item === 'string' ? item : item?.url;
      if (!url) continue;
      const img = new Image();
      ahead.set(i, img);
      img.fetchPriority = 'low';
      if (item && typeof item === 'object' && !item.local) img.referrerPolicy = 'no-referrer';
      img.onload = img.onerror = schedule;
      img.src = url;
      loading++;
    }
    return [first, end];
  }

  function claim(index) {
    const warm = ahead.get(index) || visible.get(index);
    ahead.delete(index);
    const img = warm && (!warm.complete || warm.naturalWidth) ? warm : document.createElement('img');
    img.fetchPriority = 'high';
    visible.set(index, img);
    return img;
  }

  // A decoded scroll page can still be mounted after leaving the prefetch window.
  function retainDisplayed(index) {
    const img = document.getElementById('manga-page-' + index);
    if (img?.complete && img.naturalWidth) visible.set(index, img);
  }

  function display(img, url) {
    const preview = window.mangaScanPreview?.appliedURL(img);
    if (preview && img.src !== preview) img.src = preview;
    else if (!img.src) img.src = url;
    else if (img.complete && img.naturalWidth) img.onload();
  }

  function reset() {
    plan = null;
    cancelAnimationFrame(frame);
    frame = 0;
    for (const img of ahead.values()) discard(img);
    ahead.clear();
    for (const img of visible.values()) {
      if (!img.complete || !img.naturalWidth) discard(img);
    }
    visible.clear();
  }

  function configure(images, range, mount, mounted) {
    plan = {images, range, mount, mounted};
    schedule();
  }

  return {claim, retainDisplayed, display, refresh, schedule, reset, configure};
})();
