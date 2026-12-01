(() => {
  const el = id => document.getElementById(id);
  const work = {...el('shell-main').dataset};
  let revision, busy = false;
  function draw(data) {
    revision = data.revision; el('labels').replaceChildren();
    for (const tag of data.tags) {
      const manual = data.manual.includes(tag), auto = data.automatic.includes(tag);
      const item = document.createElement('li');
      item.append(tag + ' · ' + (manual && auto ? '手工、规则' : manual ? '手工' : '规则'));
      function button(text, op) {
        const b = document.createElement('button'); b.type = 'button'; b.textContent = text;
        b.setAttribute('aria-label', text + '“' + tag + '”'); b.onclick = () => update(op, tag); item.append(b);
      }
      if (!manual) button('手工保留', 'add');
      button('移除', 'remove');
      el('labels').append(item);
    }
    if (!data.tags.length) el('labels').textContent = '暂无个人标签';
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    try {
      const response = await action(), data = await response.json();
      if (!response.ok || data.ok !== true) throw Error(data.error || '作品标签无法读写');
      draw(data); return true;
    } catch (e) { el('message').textContent = e.message; return false; }
    finally { busy = false; }
  }
  async function reload() {
    if (await run(() => fetch('/api/work-tags?' + new URLSearchParams(work)))) el('message').textContent = '已读取作品标签';
  }
  async function update(op, tag) {
    if (revision === undefined) return;
    if (await run(() => fetch('/api/work-tags',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({work,revision,op,tag})}))) {
      el('message').textContent = '标签已保存'; el('tag').value = ''; el('tag').focus();
    }
  }
  el('reload').onclick = reload;
  el('manual').onsubmit = e => { e.preventDefault(); update('add', el('tag').value.trim()); };
  reload();
})();
