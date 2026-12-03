// Directory handles and delivery receipts stay in this browser, keyed by the actual directory.
window.excerptVault = (() => {
  const activeKey = 'excerpt-vault:active:v1', lock = 'excerpt-vault:write:v1';
  let database;
  function open() {
    if (!database) database = new Promise((resolve, reject) => {
      const op = indexedDB.open('reader-excerpt-vault-v1', 1);
      op.onupgradeneeded = () => {
        op.result.createObjectStore('vaults', {keyPath:'id'});
        op.result.createObjectStore('jobs', {keyPath:'id'}).createIndex('vault', 'vault');
      };
      op.onerror = () => { database = null; reject(op.error); };
      op.onsuccess = () => resolve(op.result);
    });
    return database;
  }
  async function db(store, method, value, index) {
    const connection = await open();
    return new Promise((resolve, reject) => {
      const tx = connection.transaction(store, method === 'put' ? 'readwrite' : 'readonly', {durability:'strict'});
      const table = tx.objectStore(store);
      const op = (index ? table.index(index) : table)[method](value);
      tx.oncomplete = () => resolve(op.result);
      tx.onabort = () => reject(tx.error || Error('本机同步记录未保存'));
      tx.onerror = () => reject(tx.error || op.error);
    });
  }
  const save = job => db('jobs', 'put', job);
  const jobs = id => db('jobs', 'getAll', id, 'vault');
  const active = async () => {
    const id = localStorage.getItem(activeKey);
    return id ? await db('vaults', 'get', id) : null;
  };
  const exclusive = fn => navigator.locks.request(lock, fn);
  const mode = {mode:'readwrite'};
  function supported() {
    return window.isSecureContext && !!window.showDirectoryPicker && !!navigator.locks && !!crypto.subtle &&
      'mode' in (window.FileSystemWritableFileStream?.prototype || {});
  }
  async function connect(handle) {
    if (await handle.requestPermission(mode) !== 'granted') throw Error('未获得目录读写授权，请重新选择。');
    return exclusive(async () => {
      const list = await db('vaults', 'getAll', undefined);
      let vault;
      for (const entry of list) {
        if (await entry.handle.isSameEntry(handle)) { vault = entry; break; }
      }
      vault ||= {id:crypto.randomUUID(), notes:false, auto:false};
      vault.handle = handle;
      await db('vaults', 'put', vault);
      localStorage.setItem(activeKey, vault.id);
      return vault;
    });
  }
  async function editVault(id, changes) {
    return exclusive(async () => {
      const vault = await active();
      if (vault?.id !== id) throw Error('目录已切换，请刷新。');
      const notesChanged = 'notes' in changes && vault.notes !== changes.notes;
      Object.assign(vault, changes);
      await db('vaults', 'put', vault);
      if (notesChanged) {
        for (const job of await jobs(id)) {
          if (job.merge) { delete job.merge; await save(job); }
        }
      }
    });
  }
  async function select(id, book, item, checked) {
    return exclusive(async () => {
      if ((await active())?.id !== id) throw Error('目录已切换，请刷新。');
      const token = await excerptVaultFile.token(book, item.id);
      const key = id + ':' + token;
      const job = await db('jobs', 'get', key) ||
        {id:key, vault:id, book, annotation:item.id, token, label:item.title};
      job.selected = checked;
      if (!checked) delete job.merge;
      await save(job);
    });
  }
  async function api(url, body) {
    const res = await fetch(url, {cache:'no-store', method:body ? 'POST' : 'GET',
      headers:body ? {'Content-Type':'application/json'} : {}, body:body ? JSON.stringify(body) : undefined});
    const data = await res.json();
    if (!res.ok || data.ok === false) {
      const error = Error(data.error || '无法读取本机书库。');
      error.status = res.status;
      throw error;
    }
    return data;
  }
  const marksUrl = key => '/api/books/' + encodeURIComponent(key) + '/annotations';
  async function list(key) {
    const data = await api(marksUrl(key));
    if (!Array.isArray(data.items)) throw Error('摘录列表无法读取');
    return data.items;
  }
  async function deliver(vault, job, item, title) {
    if (!item) {
      await excerptVaultFile.sync(vault.handle, job, null, save);
      return '原摘录缺失，保留目标文件';
    }
    if (job.merge && job.merge.notes !== vault.notes) {
      delete job.merge;
      await save(job);
    }
    if (job.merge) {
      const intent = job.merge;
      const target = await excerptVaultFile.inspect(vault.handle, job);
      if (target.digest !== intent.disk && target.digest !== job.pending?.digest)
        throw Error('目录文件在核对后已变，请重新对照。');
      if (job.pending?.merge === intent.id && target.digest === job.pending.digest)
        await excerptVaultFile.sync(vault.handle, job, null, save);
    }
    if (job.merge) {
      const intent = job.merge;
      const result = await api(markUrl(job) + '/vault-merge',
        {revision:intent.revision, fields:intent.fields, include_notes:vault.notes});
      if (intent.applied !== result.revision) { intent.applied = result.revision; await save(job); }
      if (item.revision !== result.revision) {
        item = await api(markUrl(job)).then(r => r.item);
        if (item.revision !== result.revision) throw Error('本机批注在合并后已变化，请重新对照。');
      }
    }
    const source = JSON.stringify([title, item.title, item.revision, vault.notes, 'fields-v1']);
    let wanted = [job.pending, job.last].find(record => record?.source === source);
    if (!wanted) {
      const data = await api(marksUrl(job.book) + '/export', {
        items:[{id:item.id, revision:item.revision}], include_notes:vault.notes, vault_fields:true
      });
      if (typeof data.markdown !== 'string' || data.items?.length !== 1 || data.items[0].id !== item.id) {
        throw Error('导出响应与所选摘录不符');
      }
      const block = excerptVaultFile.block(job, data.markdown);
      wanted = {source, revision:item.revision, notes:vault.notes, digest:await excerptVaultFile.hash(block), block};
    }
    if (job.merge) wanted = {...wanted, merge:job.merge.id};
    await excerptVaultFile.sync(vault.handle, job, wanted, save);
    return '已同步';
  }
  async function sync(automatic = false, expectedVault) {
    return navigator.locks.request(lock, {ifAvailable:automatic}, async held => {
      if (!held) return;
      const vault = await active();
      if (expectedVault && vault?.id !== expectedVault) throw Error('目录已切换，请刷新后重试。');
      if (!vault || (automatic && !vault.auto)) return;
      if (await vault.handle.queryPermission(mode) !== 'granted') {
        throw Error('目录授权失效，请恢复当前目录授权后重试。');
      }
      const selected = (await jobs(vault.id)).filter(j => j.selected);
      if (!selected.length) return [];
      const editions = new Map((await api('/api/books')).books.map(b => [b.key, b.name]));
      const catalogs = new Map();
      const catalog = key => {
        if (!catalogs.has(key)) catalogs.set(key, list(key).then(items => new Map(items.map(i => [i.id, i]))).catch(error => {
          if (error.status === 404) return new Map();
          throw error;
        }));
        return catalogs.get(key);
      };
      for (const job of selected) {
        const previous = job.status;
        try {
          const attempt = async () => deliver(vault, job, (await catalog(job.book)).get(job.annotation), editions.get(job.book));
          try { job.status = await attempt(); }
          catch (e) {
            if (e.status !== 409) throw e;
            catalogs.delete(job.book);
            job.status = await attempt();
          }
        } catch (error) { job.status = '待处理：' + (job.merge?.applied ? '本机字段已保存，目录文件待核对。' : '') + error.message; }
        if (job.status !== previous) await save(job);
      }
      return selected;
    });
  }
  async function binding(vaultId, jobId) {
    const vault = await active(), job = await db('jobs', 'get', jobId);
    if (!vault || vault.id !== vaultId || job?.vault !== vault.id || !job.selected)
      throw Error('绑定已变化，请刷新记录。');
    return {vault, job};
  }
  const markUrl = job => marksUrl(job.book) + '/' + encodeURIComponent(job.annotation);
  async function review(vaultId, jobId) {
    return exclusive(async () => {
      const {vault, job} = await binding(vaultId, jobId);
      const common = {vaultId, jobId, name:excerptVaultFile.filename(job), notes:vault.notes};
      await api(markUrl(job)); // A removed annotation cannot be published as a new copy.
      if (await vault.handle.queryPermission(mode) !== 'granted') throw Error('请先恢复目录授权。');
      if (!job.last?.block || job.last.notes !== vault.notes ||
          await excerptVaultFile.hash(job.last.block) !== job.last.digest)
        return {...common, copy_only:true, reason:'没有可核对的共同基线，可另存本机摘录。'};
      let target;
      try { target = await excerptVaultFile.inspect(vault.handle, job); }
      catch (error) { return {...common, copy_only:true, reason:error.message}; }
      const result = await api(markUrl(job) + '/vault-preview',
        {base:job.last.block, disk:target.managed, include_notes:vault.notes});
      return {...common, ...result, target, baseDigest:job.last.digest};
    });
  }
  async function accept(review, fields) {
    return exclusive(async () => {
      const {vault, job} = await binding(review.vaultId, review.jobId);
      if (await vault.handle.queryPermission(mode) !== 'granted') throw Error('请先恢复目录授权。');
      if (review.name !== excerptVaultFile.filename(job) || review.notes !== vault.notes)
        throw Error('绑定或想法选项已变，请重新对照。');
      if (fields === null) {
        job.name = 'webnovel-' + job.token + '-' + crypto.randomUUID() + '.md';
        for (const key of ['last','pending','created','merge','bound']) delete job[key];
      } else {
        const target = await excerptVaultFile.inspect(vault.handle, job);
        if (review.copy_only || job.last?.digest !== review.baseDigest || target.digest !== review.target.digest ||
            !await target.handle.isSameEntry(review.target.handle)) throw Error('目录文件已变化，请重新对照。');
        job.merge = {id:crypto.randomUUID(), revision:review.revision, fields, notes:vault.notes, disk:target.digest};
        // An unpublished older proposal cannot acknowledge this review.
        delete job.pending;
      }
      job.status = '等待投递';
      await save(job);
    });
  }
  return {active, jobs, supported, connect, editVault, select, api, list, sync, review, accept};
})();

(() => {
  async function check() {
    if (document.hidden || !window.excerptVault.supported()) return;
    try {
      if (localStorage.getItem('excerpt-vault:active:v1')) {
        const result = await excerptVault.sync(true);
        if (result) window.dispatchEvent(new Event('excerpt-vault-updated'));
      }
    } catch (error) {
      window.dispatchEvent(new CustomEvent('excerpt-vault-error', {detail:error.message}));
    }
  }
  window.addEventListener('pageshow', check);
  window.addEventListener('online', check);
  document.addEventListener('visibilitychange', check);
  setInterval(check, 30000);
})();
