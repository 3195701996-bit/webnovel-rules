(() => {
  const base = '/api/manga-source-packages';
  const el = id => document.getElementById(id);
  let pending, generation = 0;
  async function request(path, raw) {
    const res = await fetch(path, raw === undefined ? {cache:'no-store'} : {
      method:'POST', headers:{'Content-Type':'application/json'}, body:raw
    });
    const data = await res.json();
    if (!res.ok) throw Error(data.error || ('HTTP ' + res.status));
    return data;
  }
  function reset() {
    generation++;
    pending = null;
    el('review').hidden = true;
  }
  function action(button, run) {
    button.onclick = async () => {
      button.disabled = true;
      try { await run(); } catch (err) { el('status').textContent = err.message; }
      finally { button.disabled = false; }
    };
  }
  async function refresh() {
    const {items} = await request(base);
    const list = el('installed');
    list.replaceChildren();
    if (!items.length) list.textContent = '尚未安装漫画源包';
    for (const item of items) {
      const row = document.createElement('li'), toggle = document.createElement('button');
      row.append(item.name + ' · v' + item.version + (item.enabled ? ' · 已启用 ' : ' · 已停用 '));
      toggle.textContent = item.enabled ? '停用' : '启用';
      action(toggle, async () => {
        await request(base+'/'+item.source+'/state',JSON.stringify({enabled:!item.enabled,expectedRevision:item.revision}));
        reset(); await refresh(); el('status').textContent = item.enabled ? '已停用，本机图片保留' : '已启用';
      });
      const identity = document.createElement('div');
      identity.textContent = item.packageId;
      row.append(toggle, identity); list.append(row);
    }
    return items;
  }
  async function preview(read) {
    reset();
    const ticket = generation, raw = await read();
    if (new TextEncoder().encode(raw).length > 131072) throw Error('声明超过 128 KiB');
    // Preserve raw JSON so the engine can reject duplicate fields before installation.
    const meta = await request(base+'/preview','{"package":'+raw+'}');
    const items = await refresh();
    if (ticket !== generation) return;
    const spec = JSON.parse(raw), installed = items.find(i => i.source === meta.source);
    pending = {raw,meta,enabled:installed ? installed.enabled : true};
    el('name').textContent = spec.name+' · v'+spec.version;
    el('identity').textContent = spec.packageId;
    el('hosts').textContent = '目录与图片主机：'+[...new Set(Object.values(spec.hosts).flat())].join('、');
    const additions = [...new Set(Object.values(meta.addedHosts).flat())];
    el('added').textContent = meta.action === 'upgrade' && additions.length
      ? '此次升级新增主机：' + additions.join('、') : '';
    el('install').textContent = meta.action === 'install' ? '确认安装' : '确认更新';
    el('review').hidden = false; el('status').textContent = '';
  }
  action(el('example'), () => preview(async () => {
    const res = await fetch('/static/manga-sources/cleveland-prints.manga-source.json');
    if (!res.ok) throw Error('无法读取内置样例包');
    return res.text();
  }));
  el('file').onchange = async e => {
    const file=e.target.files[0]; if (!file) return;
    try {
      await preview(async () => {
        if (file.size > 131072) throw Error('声明超过 128 KiB');
        const bytes = await file.arrayBuffer();
        try { return new TextDecoder('utf-8', {fatal:true}).decode(bytes); }
        catch { throw Error('声明文件需要 UTF-8 编码'); }
      });
    }
    catch (err) { reset(); el('status').textContent=err.message; }
    e.target.value='';
  };
  action(el('paste'),()=>preview(()=>el('json').value));
  action(el('install'), async () => {
    if (!pending) return;
    const {raw,meta,enabled}=pending;
    const body=JSON.stringify({digest:meta.digest,expectedRevision:meta.currentRevision,enabled});
    await request(base+'/install',body.slice(0,-1)+',"package":'+raw+'}');
    reset(); await refresh(); el('status').textContent='已保存';
  });
  el('cancel').onclick=reset;
  refresh().catch(err=>{el('status').textContent=err.message;});
})();
