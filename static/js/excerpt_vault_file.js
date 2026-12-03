// One managed block per edition/annotation. The surrounding UTF-8 file belongs to the reader.
window.excerptVaultFile = (() => {
  const encoder = new TextEncoder();
  const decoder = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true});
  const conflict = () => Error('文件已移动、标记有误或受管块已改动。请核对原文件后重试。');
  async function hash(text) {
    const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', encoder.encode(text)));
    return [...bytes].map(byte => byte.toString(16).padStart(2, '0')).join('');
  }
  const token = (key, id) => hash(key + '\0' + id);
  const marker = (kind, id) => '<!-- webnovel:' + kind + ':v1:' + id + ' -->';
  function block(job, markdown) {
    const url = new URL('/reader/' + encodeURIComponent(job.book), location.origin);
    url.search = '?annotation=' + encodeURIComponent(job.annotation);
    return marker('begin', job.token) + '\n' + markdown.replace(/\r\n?/g, '\n').replace(/\n+$/, '') +
      '\n\n[回到原文](<' + url.href + '>)\n' + marker('end', job.token);
  }
  function parts(text, id) {
    function boundary(kind) {
      const label = marker(kind, id);
      const found = [...text.matchAll(new RegExp('(?:^\\uFEFF?|[\\r\\n])(' + label + ')(?=[\\r\\n]|$)', 'g'))];
      if (found.length !== 1) throw conflict();
      const end = found[0].index + found[0][0].length;
      return [end - label.length, end];
    }
    const [start] = boundary('begin'), [last, end] = boundary('end');
    if (last <= start) throw conflict();
    return {prefix:text.slice(0, start), managed:text.slice(start, end), suffix:text.slice(end)};
  }
  async function contents(handle) {
    return decoder.decode(await (await handle.getFile()).arrayBuffer());
  }
  async function existing(dir, name) {
    try { return await dir.getFileHandle(name); }
    catch (error) { if (error.name === 'NotFoundError') return null; throw error; }
  }
  // Persist pending intent before file creation, and the handle before first write.
  // An existing empty file by itself does not establish ownership.
  const filename = job => job.name || 'webnovel-' + job.token + '.md';
  async function inspect(dir, job) {
    const handle = await existing(dir, filename(job));
    if (!handle || (job.bound && !await handle.isSameEntry(job.bound))) throw conflict();
    const {managed} = parts(await contents(handle), job.token);
    return {handle, managed, digest:await hash(managed)};
  }
  async function sync(dir, job, wanted, persist) {
    const name = filename(job);
    let handle = await existing(dir, name);
    if (handle && job.bound && !await handle.isSameEntry(job.bound)) throw conflict();
    let current = handle ? await contents(handle) : null;
    let range, actual;
    if (current !== null) {
      if (current === '' && !job.last && job.created && await handle.isSameEntry(job.created)) {
        range = {prefix:'', managed:'', suffix:'\n'};
      } else {
        if (!job.last && !job.pending) throw conflict();
        range = parts(current, job.token);
        actual = await hash(range.managed);
        if (job.pending && actual === job.pending.digest) {
          if (job.pending.merge && job.merge?.id === job.pending.merge) delete job.merge;
          job.last = job.pending;
          job.bound = handle;
          delete job.pending;
          delete job.created;
          await persist(job);
        } else if (actual !== (job.merge ? job.merge.disk : job.last?.digest)) throw conflict();
      }
    } else {
      if (job.last || job.created) throw conflict();
      range = {prefix:'', managed:'', suffix:'\n'};
    }
    if (!wanted) return;  // reconcile a committed write even if its source was removed
    if (actual === wanted.digest) {
      if (job.pending || job.merge || job.last?.source !== wanted.source) {
        job.last = wanted;
        if (wanted.merge === job.merge?.id) delete job.merge;
        delete job.pending;
        await persist(job);
      }
      return;
    }
    job.pending = wanted;
    await persist(job);
    if (!handle) {
      if (await existing(dir, name)) throw conflict();
      handle = await dir.getFileHandle(name, {create:true});
      job.created = handle;
      await persist(job);
      current = '';
    }
    const next = range.prefix + wanted.block + range.suffix;
    const stream = await handle.createWritable({mode:'exclusive'});
    let committed = false;
    try {
      if (stream.mode !== 'exclusive') throw Error('浏览器未提供独占写入，请用支持此功能的桌面浏览器重试。');
      async function unchanged() {
        const target = await existing(dir, name);
        if (!target || !await target.isSameEntry(handle) || await contents(target) !== current) throw conflict();
      }
      await unchanged();
      await stream.write(encoder.encode(next));
      await unchanged();
      await stream.close();
      committed = true;
      const saved = await existing(dir, name);
      if (!saved || await contents(saved) !== next) throw Error('读回核对未完成，请重试。');
    } finally {
      if (!committed) { try { await stream.abort(); } catch {} }
    }
    job.last = wanted;
    job.bound = handle;
    if (wanted.merge === job.merge?.id) delete job.merge;
    delete job.pending;
    delete job.created;
    await persist(job);
  }
  return {token, hash, block, sync, inspect, filename};
})();
