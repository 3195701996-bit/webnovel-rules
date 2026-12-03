function readestExchange(api, selected, notes, reload) {
  const el = id => document.getElementById(id);
  const message = el('readest-message'), confirm = el('readest-confirm'), rows = el('readest-rows');
  const post = (name, body) => window.requestJSON(api + '/readest/' + name, {method: 'POST', body});
  let generation = 0, exportGeneration = 0, file, token;
  el('readest-save').onclick = async () => {
    const current = ++exportGeneration;
    try {
      const reply = await post('export', {items: selected(), include_notes: notes()});
      if (current !== exportGeneration) return;
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([JSON.stringify(reply.file, null, 2)], {type: 'application/json'}));
      link.download = 'readest-annotations.json';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      message.textContent = ['已导出 ' + reply.file.annotations.length + ' 条划线', ...reply.warnings].join('。');
    } catch (e) { if (current === exportGeneration) message.textContent = e.message; }
  };
  function display(reply) {
    rows.replaceChildren(...reply.rows.map(row => {
      const li = document.createElement('li');
      li.textContent = [row.number + '. ' + row.message, row.title, row.quote].filter(Boolean).join(' · ');
      return li;
    }));
  }
  el('readest-file').onchange = async e => {
    const current = ++generation, picked = e.target.files[0];
    e.target.value = ''; file = token = null; confirm.hidden = true;
    rows.replaceChildren(); message.textContent = '';
    if (!picked) return;
    try {
      if (picked.size > 2 * 1024 * 1024) throw Error('交换文件最多 2 MiB');
      const data = JSON.parse(await picked.text());
      const reply = await post('import', {file: data, confirm: ''});
      if (current !== generation) return;
      file = data; token = reply.token; display(reply);
      const count = reply.rows.filter(r => r.status === 'ready').length;
      message.textContent = ['可导入 ' + count + ' 条', ...reply.warnings].join('。');
      confirm.hidden = count === 0;
    } catch (e) { if (current === generation) message.textContent = '无法导入：' + e.message; }
  };
  confirm.onclick = async () => {
    const current = generation;
    confirm.hidden = true;
    try {
      const reply = await post('import', {file, confirm: token});
      if (current !== generation) return;
      display(reply); message.textContent = '已导入 ' + reply.imported + ' 条划线';
      await reload();
    } catch (e) { if (current === generation) message.textContent = e.message; }
  };
  return {cancelExport() { ++exportGeneration; }};
}
