// Keep the original anchor with its history entry. Only its opaque ticket travels in the address.
function createTextLocation({param, pending, stateKey, edition, stale}) {
  function valid(anchor) {
    if (!anchor || typeof anchor[edition] !== 'string' || !anchor[edition] ||
        typeof anchor.url !== 'string' || !anchor.url || typeof anchor.revision !== 'string' || !anchor.revision ||
        !Number.isSafeInteger(anchor.paragraph) || anchor.paragraph < 0 ||
        !Number.isSafeInteger(anchor.start) || anchor.start < 0 || typeof anchor.quote !== 'string' || !anchor.quote)
      return false;
    if (edition === 'map_edition')
      return !Object.hasOwn(anchor, 'read_edition') && Number.isSafeInteger(anchor.index) && anchor.index > 0;
    return anchor.url === anchor.chapter_url && Number.isSafeInteger(anchor.chapter_index) && anchor.chapter_index > 0 &&
      Number.isSafeInteger(anchor.end) && anchor.end - anchor.start === Array.from(anchor.quote).length;
  }
  async function resolve(key, anchor) {
    // Each entry point requires its own edition-bound resolver.
    if (!key || !valid(anchor)) throw Error(stale);
    const data = await requestJSON('/api/books/' + encodeURIComponent(key) + '/locations/resolve',
      {method:'POST', cache:'no-store', body:{anchor, read:true}});
    const found = data.items?.[0];
    const chapter = data.chapter;
    if (data.count !== 1 || data.items?.length !== 1 || !valid(found) ||
        ![edition, 'url', 'revision', 'paragraph', 'start', 'quote'].every(k => found[k] === anchor[k]) ||
        chapter?.url !== anchor.url || chapter.revision !== anchor.revision ||
        chapter.index !== (edition === 'map_edition' ? found.index : found.chapter_index)) throw Error(stale);
    return chapter;
  }
  function open(key, anchor) {
    const token = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, '0')).join('');
    const entry = {key, token, anchor};
    const href = '/reader/' + encodeURIComponent(key) + '?' + param + '=' + token;
    // Carry one departure in this tab. On arrival its history entry takes over
    // so that reload and forward repeat the same strict lookup.
    try { sessionStorage.setItem(pending, JSON.stringify(entry)); }
    catch { throw Error('浏览器无法暂存阅读位置，请允许此站点使用会话存储。'); }
    location.assign(href);
  }
  function restore(key, token) {
    let entry = history.state?.[stateKey];
    if (!entry) {
      try {
        entry = JSON.parse(sessionStorage.getItem(pending));
        if (entry?.key === key && entry.token === token) {
          history.replaceState({...history.state, [stateKey]:entry}, '');
          sessionStorage.removeItem(pending);
        }
      } catch { throw Error(stale); }
    }
    if (entry?.key !== key || entry.token !== token || !valid(entry.anchor)) throw Error(stale);
    return entry.anchor;
  }
  return {resolve, open, restore};
}
const readTextLocation = createTextLocation({param:'read_hit', pending:'reader.pending-read-hit', stateKey:'readTextHit',
  edition:'read_edition', stale:'这处已读原文已变化，请返回搜索结果重新查找。'});
const mindMapLocation = createTextLocation({param:'map_hit', pending:'reader.pending-map-hit', stateKey:'mindMapHit',
  edition:'map_edition', stale:'这处导图原文已变化，请返回导图重新生成。'});
