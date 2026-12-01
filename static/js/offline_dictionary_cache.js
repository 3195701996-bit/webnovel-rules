// Only a complete dictionary has a readable catalog entry. A generation check
// prevents another tab's delete or retry from publishing interrupted batches.
const offlineDictionaryCache = (() => {
  let connection;
  function open() {
    if (!connection) connection = new Promise((resolve, reject) => {
      const req = indexedDB.open('reader-offline-dictionaries', 1);
      req.onupgradeneeded = () => {
        req.result.createObjectStore('catalog', {keyPath:'id'});
        const words = req.result.createObjectStore('words', {keyPath:['id','ordinal']});
        words.createIndex('lookup', 'keys', {multiEntry:true});
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    }).catch(error => { connection = null; throw error; });
    return connection;
  }
  function result(req) {
    return new Promise((resolve, reject) => {
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }
  async function transaction(mode, action) {
    const db = await open(), tx = db.transaction(['catalog','words'], mode);
    const done = new Promise((resolve, reject) => {
      tx.oncomplete = resolve;
      tx.onabort = () => reject(tx.error || Error('本机副本写入中断'));
    });
    try {
      const value = await action(tx.objectStore('catalog'), tx.objectStore('words'));
      await done;
      return value;
    } catch (error) {
      try { tx.abort(); } catch (_) {}
      await done.catch(() => {});
      throw error;
    }
  }
  const range = id => IDBKeyRange.bound([id, 0], [id, Number.MAX_SAFE_INTEGER]);
  const catalog = () => transaction('readonly', meta => result(meta.getAll()));
  async function remove(id, token) {
    await transaction('readwrite', async (meta, words) => {
      if (token && (await result(meta.get(id)))?.token !== token) return;
      words.delete(range(id)); meta.delete(id);
    });
  }
  async function save(dict, fetchPage) {
    const token = Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
    const ready = await transaction('readwrite', async (meta, words) => {
      if ((await result(meta.get(dict.id)))?.ready) return true;
      words.delete(range(dict.id)); meta.put({...dict, token, ready:false});
      return false;
    });
    if (ready) return;
    try {
      let offset = 0;
      while (offset !== null) {
        const page = await fetchPage(offset);
        if (!page.entries.length || page.entries[0].ordinal !== offset ||
            page.entries.at(-1).ordinal !== offset + page.entries.length - 1 ||
            (page.next_offset ?? dict.word_count) !== offset + page.entries.length) {
          throw Error('词典副本不完整，请重新保存');
        }
        await transaction('readwrite', async (meta, words) => {
          if ((await result(meta.get(dict.id)))?.token !== token) throw Error('另一窗口已更改本机副本');
          for (const e of page.entries) {
            words.put({id:dict.id, ordinal:e.ordinal, word:e.word, definition:e.definition,
              keys:e.terms.map(term => dict.id + ':' + term)});
          }
          if (page.next_offset === null) meta.put({...dict, ready:true});
        });
        offset = page.next_offset;
      }
    } catch (e) { await remove(dict.id, token); throw e; }
  }
  function lookup(q, id, offset) {
    const term = q.trim().normalize('NFKC').toLowerCase();
    return transaction('readonly', async (meta, words) => {
      const dicts = (await result(meta.getAll())).filter(d => d.ready && (!id || id === d.id));
      // IndexedDB strings sort by UTF-16. Match SQLite's UTF-8 BINARY order
      // for titles that contain characters outside the BMP, too.
      const ordered = (a, b) => {
        const left = [...a.name], right = [...b.name];
        for (let i = 0; i < Math.min(left.length, right.length); i++) {
          const delta = left[i].codePointAt(0) - right[i].codePointAt(0);
          if (delta) return delta;
        }
        return left.length - right.length || a.id.localeCompare(b.id);
      };
      dicts.sort(ordered);
      if (!dicts.length) throw Error('此浏览器没有可用的词典副本，请连接书库后保存词典');
      const results = [];
      let skip = offset;
      for (const d of dicts) {
        const index = words.index('lookup'), key = d.id + ':' + term;
        const count = await result(index.count(key));
        if (skip >= count) { skip -= count; continue; }
        await new Promise((resolve, reject) => {
          const req = index.openCursor(key);
          req.onerror = () => reject(req.error);
          req.onsuccess = () => {
            const cursor = req.result;
            if (!cursor || results.length === 21) { resolve(); return; }
            if (skip) { cursor.advance(skip); skip = 0; return; }
            const {ordinal,word,definition} = cursor.value;
            results.push({dictionary_id:d.id, dictionary_name:d.name, ordinal, word, definition});
            cursor.continue();
          };
        });
        if (results.length === 21) break;
      }
      return {results:results.slice(0,20),next_offset:results.length > 20 ? offset+20 : null};
    });
  }
  return {catalog,remove,save,lookup};
})();
