// Only the bounded gap between two observations can be credited. A suspended
// event loop or a clock adjustment ends the interval at its last known sample.
function readingMeter(save) {
  let last = null, start = null;
  function finish(end) {
    if (start !== null && end > start) save(start, end);
    start = null;
  }
  return (active, wall, mono) => {
    if (last) {
      const delta = wall - last.wall, elapsed = mono - last.mono;
      if (delta < 0 || elapsed > 12000 || delta > 12000 || Math.abs(delta - elapsed) > 500) {
        finish(last.wall);
      } else if (!active || wall - start >= 5000) finish(wall);
    }
    if (active && start === null) start = wall;
    last = active ? {wall, mono} : null;
  };
}

// The browser outbox is shared by tabs. Acknowledged IDs alone are removed;
// concurrent deliveries of the same interval are safe on the server.
const ReadingIntervals = (() => {
  const endpoint = '/api/reading-stats/intervals';
  let db, sending;
  function database() {
    if (!db) db = new Promise((resolve, reject) => {
      const req = indexedDB.open('reader-intervals-v1', 1);
      req.onupgradeneeded = () => req.result.createObjectStore('pending', {keyPath:'id'});
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    }).catch(error => { db = null; throw error; });
    return db;
  }
  async function run(mode, action) {
    const connection = await database();
    return new Promise((resolve, reject) => {
      const tx = connection.transaction('pending', mode);
      const last = action(tx.objectStore('pending'));
      tx.oncomplete = () => resolve(last?.result);
      tx.onabort = () => reject(tx.error || Error('本机统计队列不可用'));
    });
  }
  async function deliver() {
    while (true) {
      const rows = await run('readonly', store => store.getAll(null, 128));
      if (!rows.length) return;
      const response = await fetch(endpoint, {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({intervals:rows}), signal:AbortSignal.timeout(15000)});
      if (!response.ok || (await response.json()).ok !== true) throw Error('阅读区间尚未同步');
      await run('readwrite', store => { for (const row of rows) store.delete(row.id); });
    }
  }
  function sync() {
    if (!sending) sending = deliver().finally(() => { sending = null; });
    return sending;
  }
  function retry() { sync().catch(() => {}); }
  window.addEventListener('online', retry);

  function track(root, kind) {
    const selector = kind === 'novel' ? '.body > p:not([data-unavailable-image])' : '.img-wrap img, img.page-img';
    const panels = 'dialog[open], #m-sheet.open, .reader-side.open, #toc-panel.show, #settings-panel.show';
    const visible = new Set();
    const session = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16)).join('-');
    let serial = 0, suspended = false;
    const meter = readingMeter((start, end) => {
      const row = {id:session + ':' + ++serial, kind, start_ms:start, end_ms:end};
      run('readwrite', store => store.put(row)).then(retry).catch(() => {
        // Expose failed local writes on the next statistics view in this tab.
        try { sessionStorage.setItem('reading-interval-write-error', '1'); } catch {}
      });
    });
    function readable() {
      if (suspended || document.hidden || !document.hasFocus() || root.hasAttribute('aria-busy') ||
          document.querySelector(panels)) return false;
      for (const node of visible) {
        if (!node.isConnected || getComputedStyle(node).visibility !== 'visible') continue;
        const rect = node.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0 || rect.bottom <= 0 || rect.top >= innerHeight ||
            rect.right <= 0 || rect.left >= innerWidth) continue;
        const img = node.tagName === 'IMG' ? node : node.querySelector('img');
        if (img ? img.complete && img.naturalWidth > 0 : node.textContent.trim()) return true;
      }
      return false;
    }
    function sample() {
      const active = readable();
      meter(active, Date.now(), performance.now());
      if (active && window.BookActivity) {
        if (kind === 'novel') BookActivity.observe(kind, KEY, '');
        else BookActivity.observe(kind, CID, SOURCE);
      }
    }
    const observer = new IntersectionObserver(entries => {
      for (const e of entries) {
        if (e.target.isConnected && e.isIntersecting) visible.add(e.target);
        else visible.delete(e.target);
      }
      sample();
    });
    function visit(node, add) {
      if (node.nodeType !== 1) return;
      function update(el) {
        if (add) observer.observe(el);
        else { observer.unobserve(el); visible.delete(el); }
      }
      const match = add ? selector : 'p,img';
      if (node.matches(match)) update(node);
      for (const child of node.querySelectorAll(match)) update(child);
    }
    visit(root, true);
    new MutationObserver(records => {
      for (const change of records) {
        // Detached nodes can no longer match a selector referring to their parent.
        for (const node of change.removedNodes) {
          visit(node, false);
        }
        for (const node of change.addedNodes) visit(node, true);
      }
      sample();
    }).observe(root, {childList:true, subtree:true, attributes:true, attributeFilter:['aria-busy','src']});
    const panelsChanged = new MutationObserver(sample);
    for (const panel of document.querySelectorAll('dialog,#m-sheet,.reader-side,#toc-panel,#settings-panel'))
      panelsChanged.observe(panel, {attributes:true, attributeFilter:['open','class']});
    for (const event of ['load','error']) root.addEventListener(event, sample, true);
    for (const event of ['focus','blur']) window.addEventListener(event, sample);
    document.addEventListener('visibilitychange', sample);
    function suspend() { suspended = true; sample(); }
    function resume() { suspended = false; sample(); retry(); }
    window.addEventListener('pagehide', suspend);
    window.addEventListener('pageshow', resume);
    document.addEventListener('freeze', suspend);
    document.addEventListener('resume', resume);
    setInterval(sample, 5000);
    retry();
  }
  const paper = document.querySelector('#paper'), stage = document.querySelector('#stage');
  if (paper) track(paper, 'novel');
  else if (stage) track(stage, 'manga');
  return {sync};
})();
