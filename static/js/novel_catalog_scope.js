// API indices refer to the full edition even when only a few chapters are on disk.
function novelCatalogScope(chapters, local) {
  const rows = local ? chapters.filter(chapter => chapter.downloaded) : chapters;
  const ordinals = new Map(rows.map((chapter, i) => [chapter.index, i + 1]));
  const byUrl = new Map();
  if (local) {
    for (const chapter of chapters) {
      if (chapter.url) byUrl.set(chapter.url, byUrl.has(chapter.url) ? null : chapter);
    }
  }
  function adjacent(index, direction) {
    const ordinal = ordinals.get(index);
    return ordinal ? rows[ordinal - 1 + direction] : null;
  }
  function localTarget(index, url) {
    const chapter = url ? byUrl.get(url) : chapters[index - 1];
    return chapter?.downloaded ? chapter : null;
  }
  return {rows, ordinals, adjacent, localTarget};
}
