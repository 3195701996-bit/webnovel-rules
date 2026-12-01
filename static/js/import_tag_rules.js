(() => {
  const el = id => document.getElementById(id);
  const msg = text => { el('message').textContent = text; };
  const types = Object.fromEntries([...el('import-type').options].map(o => [o.value,o.text]));
  const form = el('rule-form');
  let revision, id = '', savedRule, preview, rule, deleting, shown, request = 0, saving = false;
  const selected = new Set();
  async function api(path, body) {
    const r = await fetch('/api/import-tag-rules' + path, body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {});
    const data = await r.json();
    if (!r.ok || data.ok !== true) throw Error(data.error || '规则无法读取或保存');
    return data;
  }
  function invalidate() {
    request++; preview = null; selected.clear(); el('review').hidden = true;
  }
  function edit(row) {
    if (saving) return;
    invalidate(); savedRule = row; id = row?.id || ''; el('source').value = row?.source || '';
    el('import-type').value = row?.import_type || ''; el('tags').value = (row?.tags || []).join('\n');
    el('editing').textContent = id ? '编辑规则' : '新建规则';
    el('new-rule').hidden = !id; el('delete').hidden = !id; el('source').focus();
  }
  function render(data) {
    revision = data.revision; el('rules').replaceChildren();
    if (!data.rules.length) el('rules').textContent = '暂无规则';
    for (const row of data.rules) {
      const li = document.createElement('li'), button = document.createElement('button');
      button.type = 'button'; button.textContent = '编辑'; button.onclick = () => edit(row);
      li.append((row.source || '任意来源') + ' · ' + types[row.import_type] + ' → ' + row.tags.join('、'), button);
      el('rules').append(li);
    }
  }
  async function reload() {
    if (saving) return;
    invalidate();
    const current = request;
    try {
      const data = await api('');
      if (request !== current && revision !== undefined) return;
      render(data);
      if (id) edit(data.rules.find(row => row.id === id));
      msg('已读取保存的规则');
    } catch (e) { if (request === current) msg(e.message); }
  }
  function draw() {
    const items = preview.items; el('items').replaceChildren();
    items.slice(0,shown).forEach((row,i) => {
      const li = document.createElement('li'), label = document.createElement('label');
      const ref = row.work;
      if (row.add.length) {
        const box = document.createElement('input'); box.type = 'checkbox'; box.checked = selected.has(i);
        box.onchange = () => { if (box.checked) selected.add(i); else selected.delete(i); count(); };
        label.append(box);
      }
      label.append(row.title); li.append(label);
      const changes = document.createElement('p');
      changes.textContent = [row.add.length && '可添加关联 · ' + row.add.join('、'), row.remove.length && '将移除关联 · ' + row.remove.join('、')].filter(Boolean).join(' / ');
      const details = document.createElement('details'), summary = document.createElement('summary');
      summary.textContent = '作品标识'; details.append(summary,[ref.kind,ref.source,ref.key].filter(Boolean).join(' · '));
      li.append(changes, details); el('items').append(li);
    });
    el('more').hidden = shown >= items.length;
    count();
  }
  function count() { el('count').textContent = '涉及 ' + preview.items.length + ' 部作品，已选回填 ' + selected.size + ' 部'; }
  async function check(remove) {
    if (revision === undefined || saving) return;
    invalidate(); const current = request;
    deleting = remove;
    rule = remove ? savedRule : {id,source:el('source').value.trim(),import_type:el('import-type').value,tags:el('tags').value.split('\n').map(x=>x.trim()).filter(Boolean)};
    try {
      const data = await api('/preview',{revision,rule,delete:remove});
      if (request !== current) return;
      preview = data; shown = 40; el('review').hidden = false;
      el('save').textContent = remove ? '确认删除规则' : '保存规则';
      draw(); msg('预览完成，尚未写入'); el('review-title').focus();
    } catch (e) { if (request === current) msg(e.message); }
  }
  form.oninput = invalidate;
  form.onsubmit = e => { e.preventDefault(); check(false); };
  el('delete').onclick = () => check(true);
  el('new-rule').onclick = () => edit(null);
  el('reload').onclick = reload;
  el('all').onclick = () => { preview.items.forEach((r,i) => { if (r.add.length) selected.add(i); }); draw(); };
  el('none').onclick = () => { selected.clear(); draw(); };
  el('more').onclick = () => { shown += 40; draw(); };
  el('save').onclick = async () => {
    if (!preview || saving) return;
    saving = true; el('save').disabled = true;
    try {
      render(await api('/apply',{revision,rule,delete:deleting,token:preview.token,backfill:[...selected].map(i=>preview.items[i].work)}));
      saving = false; edit(null); msg('变更已保存');
    } catch (e) { invalidate(); msg(e.message); }
    finally { saving = false; el('save').disabled = false; }
  };
  reload();
  api('/sources').then(data => {
    for (const source of data.sources) { const option = document.createElement('option'); option.value = source; el('sources').append(option); }
  }).catch(() => {});
})();
