(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  let items = [], busy = false, stopping = false, generation = 0;
  function text(tag, value) { const e = document.createElement(tag); e.textContent = value; return e; }
  async function send(path, body, type) {
    const r = await fetch('/api/rss/opml/' + path, {method:'POST', headers:{'Content-Type':type}, body});
    const data = await r.json();
    if (!r.ok) throw Error(data.error || '导入失败，请重试。');
    return data;
  }
  function controls() {
    const pending = items.filter(i => !i.done), selected = pending.filter(i => i.box.checked);
    $('select').disabled = busy || !pending.length;
    $('select').textContent = selected.length === pending.length && pending.length ? '取消全选' : '全选';
    $('import').disabled = busy || !selected.length;
    $('import').textContent = '导入所选（' + selected.length + '）';
    $('file').disabled = busy; $('stop').hidden = !busy; $('stop').disabled = stopping;
    items.forEach(i => { i.box.disabled = busy || i.done; });
  }
  $('select').onclick = () => {
    const chosen = items.some(i => !i.done && !i.box.checked);
    items.filter(i => !i.done).forEach(i => { i.box.checked = chosen; });
    controls();
  };
  $('file').onchange = async () => {
    const ticket = ++generation, file = $('file').files[0];
    $('actions').hidden = true; $('rows').replaceChildren(); items = [];
    if (!file) { $('count').textContent = ''; return; }
    $('count').textContent = '正在预览…';
    try {
      if (file.size > 1024 * 1024) throw Error('请选择 1 MiB 以内的 OPML 文件');
      const preview = await send('preview', file, 'application/xml');
      if (ticket !== generation) return;
      for (const item of preview.items) {
        const row = document.createElement('li'), label = document.createElement('label');
        const box = document.createElement('input'); box.type = 'checkbox'; box.checked = true; box.onchange = controls;
        const status = text('span', item.subscribed ? '已订阅，可补入分组' : '');
        status.setAttribute('role','status');
        label.append(box, item.title);
        const paths = item.locations.map(l => l.folders.join(' / ') || '未分组');
        row.append(label, text('p', paths.join('、')), text('small',item.url), status);
        $('rows').append(row); items.push({item, box, status, done:false});
      }
      for (const item of preview.invalid) $('rows').append(text('li', [item.title || '无标题', item.error].join(' · ')));
      $('count').textContent = '可选 ' + items.length + ' 个，重复 ' + preview.duplicates + ' 项，无效 ' + preview.invalid.length + ' 项。';
      $('actions').hidden = !items.length; controls();
    } catch (err) { if (ticket === generation) $('count').textContent = err.message; }
  };
  $('stop').onclick = () => { stopping = true; controls(); $('count').textContent = '当前订阅完成后停止。'; };
  $('import').onclick = async () => {
    if (busy) return;
    const selected = items.filter(i => !i.done && i.box.checked);
    busy = true; stopping = false; controls();
    let failures = 0, successes = 0;
    try {
      for (const row of selected) {
        if (stopping) break;
        row.status.textContent = ' 正在读取…';
        try {
          const result = await send('import', JSON.stringify(row.item), 'application/json');
          successes++; row.done = true; row.box.checked = false;
          row.status.textContent = result.added ? ' 已导入' : ' 已核对分组';
        } catch (err) { failures++; row.status.textContent = ' ' + err.message; }
      }
      $('count').textContent = (stopping ? '已停止。' : '') + '完成 ' + successes + ' 个，失败 ' + failures + ' 个。' +
        (failures ? '可再次导入所选重试。' : '');
    } finally { busy = false; controls(); }
  };
})();
