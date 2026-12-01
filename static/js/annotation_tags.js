// One editor for the reader's notes and the cross-book topic list.
function annotationTags(bookKey, item, changed, suggestions) {
  const group = document.createElement('div');
  group.className = 'excerpt-tags';
  const chips = document.createElement('div');
  const details = document.createElement('details');
  const summary = document.createElement('summary');
  summary.textContent = '编辑主题标签';
  const form = document.createElement('form');
  const label = document.createElement('label');
  label.textContent = '新标签';
  const input = document.createElement('input');
  input.required = true;
  if (suggestions) input.setAttribute('list', suggestions);
  label.append(input);
  const add = document.createElement('button');
  add.textContent = '添加标签';
  const remove = document.createElement('div');
  const status = document.createElement('span');
  status.setAttribute('role', 'status');
  form.append(label, add);
  details.append(summary, form, remove, status);
  group.append(chips, details);
  const url = '/api/books/' + encodeURIComponent(bookKey) + '/annotations/' + encodeURIComponent(item.id) + '/tags';
  let busy = false;
  async function save(tags) {
    if (busy) return;
    busy = true;
    input.readOnly = true;
    for (const button of group.querySelectorAll('button')) button.disabled = true;
    try {
      const response = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({revision:item.revision, tags})});
      const result = await response.json();
      if (!response.ok || !result.ok) throw Error(result.error || '标签保存失败。');
      Object.assign(item, result.item);
      input.value = '';
      draw();
      status.textContent = '标签已保存。';
      await changed(item);
    } catch (error) { status.textContent = error.message; }
    finally {
      busy = false;
      input.readOnly = false;
      for (const button of group.querySelectorAll('button')) button.disabled = false;
    }
  }
  function draw() {
    chips.replaceChildren();
    remove.replaceChildren();
    for (const tag of item.tags || []) {
      const pill = document.createElement('span');
      pill.className = 'topic-chip';
      pill.textContent = tag;
      chips.append(pill);
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = '移除「' + tag + '」';
      button.onclick = () => save(item.tags.filter(t => t !== tag));
      remove.append(button);
    }
  }
  form.onsubmit = event => {
    event.preventDefault();
    save([...(item.tags || []), input.value]);
  };
  draw();
  return group;
}
