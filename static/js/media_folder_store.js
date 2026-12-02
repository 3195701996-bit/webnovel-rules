// One read-only directory binding per origin. Receipts belong to the binding,
// not its display name. Removing the binding clears only these browser records.
const mediaFolderStore = (() => {
  let opening;
  function open() {
    if (!opening) opening = new Promise((resolve, reject) => {
      const op = indexedDB.open('reader-media-folder-v1', 1);
      op.onupgradeneeded = () => {
        op.result.createObjectStore('directory');
        op.result.createObjectStore('receipts', {keyPath:'path'});
      };
      op.onsuccess = () => resolve(op.result);
      op.onerror = () => { opening = null; reject(op.error); };
    });
    return opening;
  }
  async function run(stores, mode, work) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(stores, mode);
      let request;
      try { request = work(tx); }
      catch (error) { tx.abort(); reject(error); return; }
      tx.oncomplete = () => resolve(request?.result);
      tx.onabort = tx.onerror = () => reject(tx.error || Error('浏览器无法保存目录记录'));
    });
  }
  const current = () => run(['directory'], 'readonly', tx => tx.objectStore('directory').get('active'));
  const receipts = () => run(['receipts'], 'readonly', tx => tx.objectStore('receipts').getAll());
  const save = row => run(['receipts'], 'readwrite', tx => tx.objectStore('receipts').put(row));
  // Remember the first sighting of unreviewed paths too. Another shelf tab
  // may already have committed a successful import while this scan was running.
  function remember(id, files) {
    if (!files.length) return;
    return run(['directory','receipts'], 'readwrite', tx => {
      const active = tx.objectStore('directory').get('active');
      active.onsuccess = () => {
        if (active.result?.id !== id) return;
        const table = tx.objectStore('receipts');
        for (const file of files) {
          const known = table.get(file.path);
          known.onsuccess = () => { if (!known.result) table.put(file); };
        }
      };
    });
  }
  function replace(binding) {
    return run(['directory','receipts'], 'readwrite', tx => {
      tx.objectStore('receipts').clear();
      const directory = tx.objectStore('directory');
      return binding ? directory.put(binding, 'active') : directory.delete('active');
    });
  }
  // Binding changes and imports share a browser lock across shelf tabs.
  function exclusive(work) {
    return navigator.locks.request('reader-media-folder-v1', {ifAvailable:true}, lock => {
      if (!lock) throw Error('另一书架页面正在处理这个目录，请稍后重试。');
      return work();
    });
  }
  return {current, receipts, save, remember, replace, exclusive};
})();
