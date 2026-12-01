(() => {
  const base = '/api/books/' + encodeURIComponent(KEY);
  bindReadingTimeline({
    generation:() => displayedChapter,
    snapshot() {
      const position = readerLayout.capture();
      return {key:position && displayedChapter?.url,
        at:position?.paragraph ?? -1, offset:position ? (readerLayout.characterNumber(position) || 1) - 1 : 0,
        chapters:readerCatalog.rows.map(row => ({key:row.url, index:row.index, name:displayText(chapterLabel(row)),
          disabled:row.downloaded ? '' : '尚未下载'}))};
    },
    async loadMarks(signal) {
      const data = await requestJSON(base + '/bookmarks', {signal});
      return {marks:data.items.map(anchor => ({key:anchor.url, at:anchor.paragraph, offset:anchor.start, anchor,
        name:'书签 · ' + (anchor.note || anchor.quote) + ' · 第 ' + (anchor.paragraph + 1) + ' 段'}))};
    },
    async go({chapter, mark}, {signal, active, close, dialog}) {
      if (!mark) {
        await readJump({index:chapter.index, url:chapter.key, paragraph:-1}, active, close, {chapterStart:true});
        return;
      }
      const pending = beginJump();
      const current = () => active() && pending();
      const result = await requestJSON(base + '/locations/resolve', {method:'POST', signal,
        body:{anchor:mark.anchor, read:true}});
      if (!current()) return;
      if (result.count !== 1) throw Error('摘录有多个候选位置，请在“书签与正文查找”中核对上下文。');
      await readBookmarkChapter(result.chapter, result.items[0], current, dialog);
    }
  });
})();
