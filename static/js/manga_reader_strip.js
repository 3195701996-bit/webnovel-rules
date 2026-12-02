// Measurements come only from pages the pager has already displayed.
const mangaStripHint = (() => {
  const tags = new Set(['条漫', '條漫', '长条漫', '長條漫', 'webtoon', 'long strip']);
  const modes = ['scroll', 'paged', 'double'];
  let bookKey, fixedMode = null, tagged = false, decided = false;
  let manifest, geometryKey, confirmedChapter, tall = 0;
  const samples = new Set();

  function bindBook(source, cid) {
    bookKey = 'manga_strip_mode:' + JSON.stringify([source, cid]);
    geometryKey = 'manga_strip_geometry:' + JSON.stringify([source, cid]);
    try {
      confirmedChapter = localStorage.getItem(geometryKey);
      const stored = localStorage.getItem(bookKey);
      if (modes.includes(stored)) settings.mode = fixedMode = stored;
    } catch (e) {}
    syncControls();
  }

  function syncControls() {
    document.getElementById('strip-auto').checked = settings.stripAuto === true;
    const button = document.getElementById('strip-book-mode');
    const label = {scroll:'滚动', paged:'单页', double:'双页'}[fixedMode];
    button.textContent = label ? '已固定' + label + ' · 恢复跟随' : '固定当前排版';
  }

  function storeMode(mode) {
    fixedMode = mode;
    try {
      if (mode === null) localStorage.removeItem(bookKey);
      else localStorage.setItem(bookKey, mode);
    } catch (e) {}
    syncControls();
  }

  function setTags(raw) {
    const labels = typeof raw === 'string' ? raw.split(/[,，、;；|]/) : raw;
    tagged = Array.isArray(labels) && labels.some(v => typeof v === 'string' && tags.has(v.trim().toLowerCase()));
  }

  function eligible(imgs) {
    return imgs && !decided && !fixedMode && !window._bookPageDirection && !imgs.doublePages?.length &&
      settings.mode !== 'guided' && settings.mode !== 'scroll' && imgs === window._curImgs && _curChId === chapters[chIdx]?.id;
  }

  function switchLayout(mode) {
    const old = settings.mode;
    if (mode === old) return;
    const imgs = window._curImgs;
    const ready = !loading && _curChId && _curChId === chapters[chIdx]?.id && imgs?.length;
    const slot = ready ? (old === 'scroll' ? currentPage() - 1 : _pageIdx) : 0;
    settings.mode = mode;
    if (ready) {
      // Keep the original selected leaf (including the second one in a spread).
      pg0 = imgs.pageNumbers?.[slot] ?? slot + 1;
      const decoded = mode === 'scroll' ? Array.from(document.querySelectorAll('#stage .page-img'))
        .filter(img => img.complete && img.naturalWidth) : [];
      if (mode === 'guided' && old === 'scroll') readerPageWindow.retainDisplayed(slot);
      renderChapter(imgs, chapters[chIdx].name, mode === 'scroll' || mode === 'guided' || old === 'guided');
      if (mode === 'scroll') {
        // A CDN page may be non-cacheable. Reparent the decoded leaves before the
        // normal scroll window requests any visible pages.
        for (const img of decoded) {
          const index = Number(img.id.slice('manga-page-'.length));
          const wrap = document.querySelector('#stage .img-wrap[data-idx="' + index + '"]');
          img.onload = img.onerror = null;
          img.removeAttribute('class');
          img.alt = 'p' + (index + 1);
          img.dataset.mountSettled = '1';
          wrap.replaceChildren(img);
        }
        scrollToPage(slot + 1);
        syncReaderProgress();
      }
    }
    syncSettingsUI();
  }

  function choose(imgs, scroll) {
    if (loading || !eligible(imgs) || !document.getElementById('manga-page-' + _pageIdx)?.naturalWidth ||
        document.querySelector('#stage .page-ph')) return;
    decided = true;
    document.querySelector('#stage .strip-hint')?.remove();
    if (scroll) switchLayout('scroll');
    return true;
  }

  function chapterSignature(imgs) {
    return JSON.stringify([_curChId, LOCAL_CATALOG, imgs.length,
      imgs.pageNumbers?.[0] ?? 1, imgs.pageNumbers?.at(-1) ?? imgs.length]);
  }

  function refresh() {
    const imgs = manifest;
    const previous = document.querySelector('#stage .strip-hint');
    if (!eligible(imgs)) { previous?.remove(); return; }
    const geometry = tall >= 3 && tall * 4 >= samples.size * 3;
    const reason = tagged ? '本书标为条漫' : geometry ? '多页正文为长图' : '';
    if (settings.stripAuto === true) {
      previous?.remove();
      const chapter = chapterSignature(imgs);
      const anchor = document.getElementById('manga-page-' + _pageIdx);
      const original = imgs.pageNumbers?.[_pageIdx] ?? _pageIdx + 1;
      // Reopening a known chapter still needs a decoded, tall body page at the live anchor.
      const corroborated = chapter === confirmedChapter && original > 1 && anchor?.naturalWidth > 0 &&
        anchor.naturalHeight >= 3 * anchor.naturalWidth;
      if (reason || corroborated) {
        if (choose(imgs, true) && geometry && !tagged && confirmedChapter !== chapter) {
          confirmedChapter = chapter;
          if (!globalThis.readerPrivate) {
            try { localStorage.setItem(geometryKey, chapter); } catch (e) {}
          }
        }
      }
      return;
    }
    if (!reason) { previous?.remove(); return; }
    const banner = document.querySelector('#stage .chap-banner');
    if (!banner || previous) return;
    const hint = document.createElement('div');
    hint.className = 'strip-hint';
    hint.append(reason + '　');
    for (const [label, accept] of [['本次连续阅读', true], ['保持翻页', false]]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn small';
      button.textContent = label;
      button.onclick = () => { if (hint.isConnected) choose(imgs, accept); };
      hint.append(button);
    }
    banner.append(hint);
  }

  function seen(imgs, slot, img) {
    if (manifest !== imgs) { manifest = imgs; samples.clear(); tall = 0; }
    const page = imgs.pageNumbers?.[slot] ?? slot + 1;
    if (page > 1 && !samples.has(page) && img.naturalWidth > 0 && img.naturalHeight > 0) {
      samples.add(page);
      if (img.naturalHeight >= 3 * img.naturalWidth) tall++;
    }
    // Cached leaves can finish inside showPage(). Allow the entire spread and
    // chapter restore to mount before changing layout; discard older renders.
    const generation = _curGen;
    queueMicrotask(() => { if (generation === _curGen) refresh(); });
  }

  function manual(mode) {
    if (!modes.includes(mode)) return true;
    decided = true;
    document.querySelector('#stage .strip-hint')?.remove();
    if (settings.stripAuto !== true && !fixedMode) return false;
    storeMode(mode);
    switchLayout(mode);
    return true;
  }

  function setAuto(on) {
    settings.stripAuto = on;
    saveSettings();
    refresh();
  }

  function toggleBookMode() {
    const release = fixedMode !== null;
    storeMode(release ? null : settings.mode);
    decided = !release;
    if (release) switchLayout(defaultReaderMode);
    refresh();
  }

  return {bindBook, setTags, seen, manual, setAuto, toggleBookMode, switchLayout};
})();
