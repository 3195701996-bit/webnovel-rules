// Compare two decodes of the same original. Only the explicitly applied page
// survives closing the dialog, for the lifetime of this chapter manifest.
(() => {
  const byId = id => document.getElementById(id);
  const dialog = byId('scan-preview'), viewport = byId('scan-viewport');
  const leaf = byId('scan-leaf'), before = byId('scan-before'), after = byId('scan-after');
  const apply = byId('scan-apply'), status = byId('scan-status');
  let pages, slot, job, original, enhanced, showing, applied;

  function release(url) { if (url) URL.revokeObjectURL(url); }
  function discardPreview() {
    job?.abort();
    job = null;
    viewport.replaceChildren();
    if (original !== applied?.original) release(original);
    if (enhanced !== applied?.enhanced) release(enhanced);
    original = enhanced = showing = null;
  }
  function sourceURL(items, index) {
    const item = items[index], url = typeof item === 'string' ? item : item.url;
    if (url.startsWith('/api/')) return url;  // includes local/cached replica constraints
    if (!LOCAL_CATALOG && SOURCE !== 'komga' && !SOURCE.startsWith('ext_') && /^https?:\/\//i.test(url)) {
      // The CDN manifest may have been reordered since the reader opened.
      // Reuse its precise page URL through the reader's existing guarded proxy.
      return '/api/manga/' + encodeURIComponent(SOURCE) + '/' + encodeURIComponent(CID)
        + '/chapter/' + encodeURIComponent(_curChId) + '/proxy?' + new URLSearchParams({u:url});
    }
    const number = items.pageNumbers?.[index] ?? index + 1;
    return '/api/manga/' + encodeURIComponent(SOURCE) + '/' + encodeURIComponent(CID)
      + '/chapter/' + encodeURIComponent(_curChId) + '/img/' + (number - 1)
      + (LOCAL_CATALOG ? '?catalog=local' : '');
  }
  function mounted(index) { return byId('manga-page-' + index); }
  function clearApplied() {
    if (!applied) return;
    if (applied.pages === window._curImgs) {
      const img = mounted(applied.slot);
      if (img && img.src === applied.enhanced) img.src = applied.readerURL;
    }
    release(applied.original);
    release(applied.enhanced);
    applied = null;
  }
  window.mangaScanPreview = {
    appliedURL(img) {
      if (applied && applied.pages === window._curImgs && img.id === 'manga-page-' + applied.slot)
        return applied.enhanced;
      return '';
    }
  };
  function show(url) {
    showing = url;
    const img = viewport.firstElementChild;
    if (img && url) {
      img.src = url;
      img.alt = url === enhanced ? '当前页去网纹效果' : '当前页原图';
    }
    before.disabled = !original;
    after.disabled = !enhanced && !!job;
    after.textContent = !enhanced && !job ? '重试去网纹' : '去网纹';
    before.setAttribute('aria-pressed', String(!!url && url === original));
    after.setAttribute('aria-pressed', String(!!url && url === enhanced));
    apply.disabled = !url || (!enhanced && applied?.pages !== pages);
  }
  async function imageBlob(response) {
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.error || '读取图片失败（HTTP ' + response.status + '）');
    }
    if (!response.headers.get('Content-Type')?.startsWith('image/')) throw new Error('收到的内容不是图片');
    if (Number(response.headers.get('Content-Length')) > 48 * 1024 * 1024) throw new Error('单页文件过大');
    return response.blob();
  }
  async function decode(url) {
    const img = new Image();
    img.src = url;
    await img.decode();
    return img;
  }
  async function load() {
    discardPreview();
    const ctrl = new AbortController();
    job = ctrl;
    const index = slot = Number(leaf.value);
    const number = pages.pageNumbers?.[index] ?? index + 1;
    byId('scan-page').textContent = '原第 ' + number + ' 页';
    show(null);
    status.textContent = '正在读取原页…';
    try {
      if (applied?.pages === pages && applied.slot === index) {
        original = applied.original;
        enhanced = applied.enhanced;
      } else {
        const blob = await imageBlob(await fetch(sourceURL(pages, index), {signal:ctrl.signal}));
        if (job !== ctrl) return;
        original = URL.createObjectURL(blob);
        const img = await decode(original);
        if (job !== ctrl) return;
        viewport.replaceChildren(img);
        show(original);
        status.textContent = '正在去除细网纹…';
        const processed = await imageBlob(await fetch('/api/manga/scan-enhancement', {
          method:'POST', body:blob, signal:ctrl.signal
        }));
        if (job !== ctrl) return;
        enhanced = URL.createObjectURL(processed);
      }
      const img = await decode(enhanced);
      if (job !== ctrl) return;
      viewport.replaceChildren(img);
      job = null;
      show(enhanced);
      status.textContent = '增强仅用于本次阅读选中的一页。';
    } catch (error) {
      if (job !== ctrl) return;
      job = null;
      release(enhanced);
      enhanced = null;
      if (!viewport.firstElementChild) { release(original); original = null; }
      show(original);
      status.textContent = error.message || '此页增强失败，可返回继续阅读。';
    }
  }
  byId('scan-open').onclick = () => {
    pages = window._curImgs;
    const index = settings.mode === 'scroll' ? currentPage() - 1 : _pageIdx;
    dialog.showModal();
    viewport.classList.remove('actual');
    byId('scan-size').setAttribute('aria-pressed', 'false');
    leaf.replaceChildren();
    leaf.hidden = true;
    if (loading || !_curChId || !pages?.[index]) {
      show(null);
      after.disabled = true;
      byId('scan-page').textContent = '';
      status.textContent = '当前没有可比较的漫画页。';
      return;
    }
    const spread = settings.mode === 'double' && innerWidth >= 760;
    const layout = readerSpreadLayout(pages, spread ? 2 : 1);
    const screen = layout.screen[index], end = layout.starts[screen + 1] ?? pages.length;
    for (let i = layout.starts[screen]; i < end; i++) {
      leaf.add(new Option('原第 ' + (pages.pageNumbers?.[i] ?? i + 1) + ' 页', String(i)));
    }
    leaf.value = String(index);
    leaf.hidden = leaf.length === 1;
    load();
  };
  leaf.onchange = load;
  byId('scan-close').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    if (!dialog.open) { discardPreview(); pages = null; }
  });
  byId('scan-size').onclick = event => {
    const actual = viewport.classList.toggle('actual');
    event.currentTarget.setAttribute('aria-pressed', String(actual));
  };
  before.onclick = () => show(original);
  after.onclick = () => enhanced ? show(enhanced) : load();
  apply.onclick = () => {
    if (!showing || pages !== window._curImgs) return;
    const img = mounted(slot);
    if (showing === enhanced) {
      if (applied?.enhanced !== enhanced) {
        clearApplied();
        const item = pages[slot];
        const readerURL = img?.currentSrc || (typeof item === 'string' ? item : item.url);
        applied = {pages, slot, readerURL, original, enhanced};
        if (img) img.src = enhanced;
      }
    } else if (applied?.pages === pages && applied.slot === slot) {
      clearApplied();
    }
    const number = pages.pageNumbers?.[slot] ?? slot + 1;
    toast('原第 ' + number + ' 页已' + (showing === enhanced ? '使用去网纹' : '恢复原图'));
    dialog.close();
    toggleSettings();
    byId('stage').focus({preventScroll:true});
  };
  new MutationObserver(() => {
    if (applied && applied.pages !== window._curImgs) clearApplied();
    if (dialog.open && pages !== window._curImgs) dialog.close();
  }).observe(byId('stage'), {childList:true});
})();
