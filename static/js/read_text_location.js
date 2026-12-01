// Keep the original anchor with its history entry. Only its opaque ticket travels in the address.
const readTextLocation = (() => {
  const pending = 'reader.pending-read-hit';
  const stale = '这处已读原文已变化，请返回搜索结果重新查找。';
  function valid(anchor) {
    return anchor && typeof anchor.read_edition === 'string' && !!anchor.read_edition &&
      typeof anchor.url === 'string' && !!anchor.url && anchor.url === anchor.chapter_url &&
      Number.isSafeInteger(anchor.chapter_index) && anchor.chapter_index > 0 &&
      typeof anchor.revision === 'string' && !!anchor.revision &&
      Number.isSafeInteger(anchor.paragraph) && anchor.paragraph >= 0 &&
      Number.isSafeInteger(anchor.start) && anchor.start >= 0 && Number.isSafeInteger(anchor.end) &&
      typeof anchor.quote === 'string' && !!anchor.quote && anchor.end - anchor.start === Array.from(anchor.quote).length;
  }
  async function resolve(key, anchor) {
    // Omitting read_edition would select the ordinary bookmark relocation API.
    if (!key || !valid(anchor)) throw Error(stale);
    const data = await requestJSON('/api/books/' + encodeURIComponent(key) + '/locations/resolve',
      {method:'POST', cache:'no-store', body:{anchor, read:true}});
    const found = data.items?.[0];
    const chapter = data.chapter;
    if (data.count !== 1 || data.items?.length !== 1 || !valid(found) ||
        !['read_edition', 'url', 'revision', 'paragraph', 'start', 'end', 'quote'].every(k => found[k] === anchor[k]) ||
        chapter?.url !== anchor.url || chapter.revision !== anchor.revision ||
        chapter.index !== found.chapter_index) throw Error(stale);
    return chapter;
  }
  function open(key, anchor) {
    const token = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, '0')).join('');
    const entry = {key, token, anchor};
    const href = '/reader/' + encodeURIComponent(key) + '?read_hit=' + token;
    // Carry one departure in this tab. On arrival its history entry takes over
    // so that reload and forward repeat the same strict lookup.
    try { sessionStorage.setItem(pending, JSON.stringify(entry)); }
    catch { throw Error('浏览器无法暂存阅读位置，请允许此站点使用会话存储。'); }
    location.assign(href);
  }
  function restore(key, token) {
    let entry = history.state?.readTextHit;
    if (!entry) {
      try {
        entry = JSON.parse(sessionStorage.getItem(pending));
        if (entry?.key === key && entry.token === token) {
          history.replaceState({...history.state, readTextHit:entry}, '');
          sessionStorage.removeItem(pending);
        }
      } catch { throw Error(stale); }
    }
    if (entry?.key !== key || entry.token !== token || !valid(entry.anchor)) throw Error(stale);
    return entry.anchor;
  }
  return {resolve, open, restore};
})();
