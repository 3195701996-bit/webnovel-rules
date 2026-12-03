// The draft is local to this open review. Same-field conflicts have no default selection.
function showExcerptReview(container, review, apply) {
  container.replaceChildren();
  function add(parent, tag, text) {
    const element = document.createElement(tag);
    element.textContent = text;
    parent.append(element);
    return element;
  }
  const message = add(container, 'p', review.reason || '请逐项核对后保存。');
  message.setAttribute('role', 'status');
  const editors = {}, ready = {};
  let restore, save;
  const update = () => { if (save) save.disabled = Object.values(ready).some(v => !v) || (restore && !restore.checked); };
  const labels = {quote:'引文（只读）', note:'个人想法', tags:'标签'};
  const display = value => Array.isArray(value) ? value.join('\n') : value;
  if (!review.copy_only) {
    for (const field of ['quote','note','tags'].filter(k => k in review.local)) {
      const group = add(container, 'fieldset', '');
      add(group, 'legend', labels[field]);
      for (const [k,label] of [['base','上次成功'],['local','本机批注'],['disk','目录文件']]) {
        add(group, 'strong', label);
        add(group, 'pre', display(review[k][field]) || '（空）');
      }
      if (field === 'quote') {
        if (review.restore_quote) {
          const label = add(group, 'label', '恢复本机只读引文');
          restore = document.createElement('input'); restore.type = 'checkbox'; label.prepend(restore);
          restore.onchange = update;
        }
        continue;
      }
      const conflict = review.conflicts.includes(field);
      if (conflict) add(group, 'p', '两侧都修改了此字段，请选择或手动合并。');
      const label = add(group, 'label', '合并后的' + labels[field] + (field === 'tags' ? '（每行一个）' : ''));
      const input = document.createElement('textarea'); label.append(input);
      input.value = conflict ? '' : display(review.values[field]);
      ready[field] = !conflict;
      input.oninput = () => { ready[field] = true; update(); };
      editors[field] = input;
      for (const [k,label] of [['local','采用本机'],['disk','采用目录']]) {
        add(group, 'button', label + labels[field]).onclick = () => {
          input.value = display(review[k][field]); input.oninput();
        };
      }
    }
    save = add(container, 'button', '确认逐字段合并');
    save.onclick = () => submit(Object.fromEntries(Object.entries(editors).map(([k,e]) =>
      [k, k === 'tags' ? e.value.split('\n').filter(Boolean) : e.value])));
    update();
  }
  const copy = add(container, 'button', '另存本机摘录并继续投递');
  copy.onclick = () => submit(null);
  add(container, 'button', '关闭对照').onclick = () => container.replaceChildren();
  async function submit(fields) {
    copy.disabled = true; if (save) save.disabled = true;
    try { await apply(fields); }
    catch (error) { message.textContent = error.message; copy.disabled = false; update(); }
  }
}
