async function showRssAudio(panel, path) {
  const form = panel.querySelector('form');
  const button = form.querySelector('button');
  const list = panel.querySelector('ul');
  const status = panel.querySelector('.audio-status');
  const details = panel.querySelector('.audio-details');
  let declaration;
  function clock(ms) {
    const seconds = Math.floor(ms / 1000);
    return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
  }
  async function load() {
    const data = await requestJSON(path);
    declaration = data.current;
    form.hidden = !declaration;
    details.textContent = declaration ? [
      declaration.format.toUpperCase(), declaration.size === null ? '大小未知' : '预计 ' + declaration.size + ' 字节',
      data.changed && '出版方已更改附件，原副本和停点已保留。'
    ].filter(Boolean).join(' · ') : '出版方已移除附件。';
    button.textContent = data.editions.length ? '核对并保存出版方版本' : '保存本集音频';
    list.replaceChildren();
    for (const [i, v] of data.editions.entries()) {
      const li = document.createElement('li');
      const a = document.createElement('a');
      a.href = '/audiobooks/' + encodeURIComponent(v.id);
      a.textContent = '收听副本 ' + (data.editions.length - i) + ' · ' + v.format.toUpperCase() + ' · ' +
        v.size + ' 字节 · ' + clock(v.position_ms) + ' / ' + clock(v.duration_ms);
      li.append(a);
      list.append(li);
    }
  }
  form.hidden = true;
  panel.hidden = false;
  try { await load(); } catch (error) { status.textContent = error.message; }
  form.onsubmit = async event => {
    event.preventDefault();
    if (button.disabled || !declaration) return;
    const budget = form.elements.budget.valueAsNumber * 1024;
    button.disabled = true;
    status.textContent = '正在保存音频…';
    const hadCopy = !!list.children.length;
    try {
      const result = await requestJSON(path, {method:'POST', timeout:330000,
        body:{revision:declaration.revision, budget_bytes:budget}});
      await load();
      status.textContent = result.created ? (hadCopy ? '已另存新版，原副本和停点已保留。' : '已保存，可离线收听。') :
        '与已存副本相同，停点已保留。';
    } catch (error) {
      status.textContent = error.message;
    } finally { button.disabled = false; }
  };
}
