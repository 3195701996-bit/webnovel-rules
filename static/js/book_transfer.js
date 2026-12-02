(() => {
  const el = id => document.getElementById(id);
  const labels = {progress:'续读位置',history:'漫画进度与已读章节',favorite:'收藏记录',bookmarks:'书签与备注',annotations:'小说划线与私人批注',shelves:'书架分组',intent:'阅读状态',keep:'清洗例外',subscription:'追更目录',display:'个人漫画资料与封面'};
  const origin = new URLSearchParams(location.search);
  const saving = origin.has('kind');
  let exportQuery, receipt, generation = 0, applying = false;
  function summary(d) {
    return [d.title, d.files + ' 个文件 · ' + (d.bytes / 1048576).toFixed(2) + ' MB',
      '随书记录：' + (d.records.map(k => labels[k]).filter(Boolean).join('、') || '无')].join('\n');
  }
  async function json(path, options) {
    const r = await fetch(path, options);
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || '请求失败');
    return data;
  }
  function notice(message) { el('summary').textContent = message; }
  function hideActions() {
    for (const id of ['commit','cancel','retry','open','download']) el(id).hidden = true;
  }
  function dispose(r) {
    if (r) fetch('/api/transfer/import/' + r.token,{method:'DELETE',keepalive:true}).catch(() => {});
  }
  async function preview() {
    if (applying) return;
    const mine = ++generation;
    dispose(receipt); receipt = null; exportQuery = null; hideActions();
    if (saving) el('dav-save').disabled = true;
    try {
      if (saving) {
        notice('正在统计作品文件和阅读记录…');
        const q = new URLSearchParams(origin);
        q.set('originals', el('orig').checked ? '1' : '0');
        const d = await json('/api/transfer/preview?' + q);
        if (mine !== generation) return;
        q.set('revision',d.revision); exportQuery = q;
        el('dav-save').disabled = !el('dav-root').value;
        el('download').href = '/api/transfer/export?' + q;
        el('download').hidden = false;
        notice(summary(d));
      } else {
        const file = el('file').files[0];
        if (!file) { notice(''); return; }
        notice('正在校验文件并核对本机书库…');
        const d = await json('/api/transfer/import',{method:'POST',body:file});
        if (mine !== generation) { dispose(d); return; }
        receipt = d;
        const state = {new:'确认后加入本机书库。',identical:'本机已有相同文件，可补入随书记录。',conflict:'本机同一版本已有不同内容，已保留现有作品。'};
        notice(summary(d) + '\n' + state[d.status] + (d.conflicts.length ? '\n已有记录：' + d.conflicts.map(k => labels[k]).join('、') + '。保留本机位置和同一书签的备注，合并可补入的记录。' : ''));
        el('commit').hidden = d.status === 'conflict'; el('cancel').hidden = false;
      }
    } catch (err) { if (mine === generation) { notice(err.message); el('retry').hidden = false; } }
  }
  el('commit').onclick = async () => {
    if (!receipt || applying) return;
    applying = true; el('file').disabled = true; el('commit').disabled = true; el('cancel').disabled = true;
    try {
      const d = await json('/api/transfer/import/'+receipt.token,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:receipt.revision})});
      receipt = null; hideActions(); el('file').value = '';
      notice('导入完成。');
      el('open').href = d.kind === 'novel' ? '/novel_detail?' + new URLSearchParams({key:d.key}) :
        '/manga_detail?' + new URLSearchParams({source:d.source,id:d.key,catalog:'local'});
      el('open').hidden = false;
    } catch (err) { notice(err.message); el('retry').hidden = false; }
    finally { applying = false; el('file').disabled = el('commit').disabled = el('cancel').disabled = false; }
  };
  el('cancel').onclick = () => { el('file').value = ''; preview(); notice('已取消导入。'); };
  el('orig').onchange = el('file').onchange = el('retry').onclick = preview;
  window.addEventListener('pagehide', () => { if (!applying) { ++generation; dispose(receipt); receipt = null; } });
  window.addEventListener('pageshow', e => { if (e.persisted) preview(); });
  if (saving) {
    el('dav').ontoggle = async () => {
      if (!el('dav').open || applying) return;
      try {
        const data = await json('/api/private-files');
        el('dav-root').replaceChildren(...data.items.map(r => new Option(r.name, r.id)));
        el('dav-save').disabled = !exportQuery || !el('dav-root').value;
        if (!data.items.length) notice('请先在「管理位置」添加本人使用的 WebDAV 目录。');
      } catch (err) { notice(err.message); }
    };
    el('dav-save').onclick = async () => {
      if (applying || !exportQuery || !el('dav-root').value) return;
      applying = true; el('orig').disabled = el('dav-root').disabled = el('dav-save').disabled = true;
      try {
        notice('正在保存单书转移包…');
        const r = await json('/api/private-files/' + encodeURIComponent(el('dav-root').value) + '/save-book?' + exportQuery,
          {method:'POST'});
        notice('已保存到所选位置：' + r.name);
      } catch (err) { notice(err.message); el('retry').hidden = false; }
      finally { applying = false; el('orig').disabled = el('dav-root').disabled = el('dav-save').disabled = false; }
    };
    if (document.referrer && new URL(document.referrer).origin === location.origin) {
      el('back').href = document.referrer; el('back').textContent = '← 返回作品';
    }
  }
  preview();
})();
