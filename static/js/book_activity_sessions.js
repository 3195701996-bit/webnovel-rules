// A history entry owns one reading session. Each pending event owns a separate
// localStorage key, so parallel tabs can replay and acknowledge independently.
window.BookActivity = (() => {
  const prefix = 'book-activity:pending:', intent = 'book-activity:reread';
  let observed = false, inFlight;
  function uuid() {
    if (crypto.randomUUID) return crypto.randomUUID();
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
    const hex = Array.from(b, x => x.toString(16).padStart(2, '0')).join('');
    return [hex.slice(0,8), hex.slice(8,12), hex.slice(12,16), hex.slice(16,20), hex.slice(20)].join('-');
  }
  function reread(path) {
    const url = new URL(path, location.href);
    const id = uuid();
    try {
      sessionStorage.setItem(intent, id);
      url.searchParams.set('activity_reread', id);
    } catch {}
    location.assign(url);
  }
  async function deliver() {
    const keys = Object.keys(localStorage).filter(k => k.startsWith(prefix));
    let count = 0, rejected = false;
    for (const key of keys) {
      const body = localStorage.getItem(key);
      if (!body) continue;
      const res = await fetch('/api/book-activity/sessions', {method:'POST', headers:{'Content-Type':'application/json'}, body,
        signal:AbortSignal.timeout(15000)});
      if (res.status === 400 || res.status === 409) { rejected = true; continue; }
      if (!res.ok || (await res.json()).ok !== true) throw Error('阅读会话尚未同步');
      localStorage.removeItem(key);
      count++;
    }
    if (rejected) throw Error('部分阅读会话尚未同步');
    return count;
  }
  function sync() {
    if (!inFlight) inFlight = deliver().finally(() => { inFlight = null; });
    return inFlight;
  }
  function observe(kind, key, source) {
    if (observed || !key || (kind === 'manga' && !source)) return;
    try {
      const url = new URL(location.href);
      let row = history.state?.bookActivity;
      if (!row || row.kind !== kind || row.key !== key || row.source !== source) {
        const token = url.searchParams.get('activity_reread');
        const explicit = token && token === sessionStorage.getItem(intent);
        row = {kind, key, source, session_id:explicit ? token : uuid(), at_ms:Date.now(), mode:explicit ? 'reread' : 'read'};
      }
      url.searchParams.delete('activity_reread');
      history.replaceState({...history.state, bookActivity:row}, '', url);
      if (row.mode === 'reread') sessionStorage.removeItem(intent);
      localStorage.setItem(prefix + row.session_id, JSON.stringify(row));
      observed = true;
      sync().catch(() => {});
    } catch {
      try { sessionStorage.setItem('book-activity:storage-error', '1'); } catch {}
    }
  }
  window.addEventListener('online', () => sync().catch(() => {}));
  return {reread, observe, sync};
})();
