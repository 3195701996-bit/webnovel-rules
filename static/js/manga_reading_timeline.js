(() => {
  const base = '/api/manga/' + encodeURIComponent(SOURCE) + '/' + encodeURIComponent(CID);
  bindReadingTimeline({
    generation:() => _curGen,
    snapshot() {
      const imgs = window._curImgs;
      const slot = settings.mode === 'scroll' && imgs?.length ? currentPage() - 1 : _pageIdx;
      return {key:_curChId, at:imgs?.pageNumbers?.[slot] ?? slot + 1, offset:0,
        chapters:chapters.map(ch => ({key:ch.id, name:ch.name || ch.id, boundary:'话首', startAt:1,
          disabled:!navigator.onLine && !LOCAL_CATALOG && ch.id !== _curChId &&
            !window._dlSet?.has(ch.id) && !partialChapterIds.has(ch.id) ? '离线，未下载' : ''}))};
    },
    async loadMarks(signal) {
      const data = await requestJSON(base + '/bookmarks', {signal});
      const marks = [...data.items, ...(data.embedded || [])].map(mark => ({
        key:mark.chapter_id, at:mark.page, offset:0,
        name:(mark.note || mark.name || '页书签') + ' · 原第 ' + mark.page + ' 页'
      }));
      return {marks, notice:data.embedded_error || ''};
    },
    async go({chapter, mark}, {signal, active, close}) {
      const index = chapters.findIndex(ch => ch.id === chapter.key);
      if (loading || index < 0 || chapters.filter(ch => ch.id === chapter.key).length !== 1)
        throw Error('当前目录无法唯一定位此话，请重新读取时间线。');
      const original = mark?.at ?? 1;
      const generation = _curGen;
      const same = _curChId === chapter.key;
      const manifest = same ? null : await requestJSON(chapterManifestUrl(chapter.key, LOCAL_CATALOG || !navigator.onLine),
        {signal, timeout:45000});
      if (!active()) return;
      if (generation !== _curGen || (manifest?.chapter_id != null && String(manifest.chapter_id) !== String(chapter.key)))
        throw Error('章节已变化，请重新读取时间线。');
      const images = same ? window._curImgs : manifest.images;
      if (!Array.isArray(images) || !images.length) throw Error('此话没有可读页。');
      const numbers = same ? images.pageNumbers : manifest.page_numbers;
      checkOriginalPageNumbers(numbers, images.length, images);
      const slot = mangaOriginalSlot(images, numbers, original);
      if (!Number.isSafeInteger(slot) || slot < 0 || slot >= images.length) throw Error('原第 ' + original + ' 页当前不可读。');
      close();
      if (!same) { jumpChapter(index, original, manifest); return; }
      chapterChosen = true;
      _resumeInexact = false;
      pg0 = original;
      if (settings.mode === 'scroll') scrollToPage(slot + 1);
      else {
        const view = document.querySelector('.page-view');
        _pageIdx = slot;
        showPage(view, images, view.classList.contains('double') ? 2 : 1, _curGen, _curChId);
      }
      history.replaceState(history.state, '', readerChapterUrl(index, original));
      scheduleProgressSave();
    },
    onClose:() => window.scheduleReaderControlsHide()
  });
})();
