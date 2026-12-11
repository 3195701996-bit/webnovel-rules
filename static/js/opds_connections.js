(() => {
  const el = id => document.getElementById(id);
  const form = el('private-editor');
  const field = name => form.elements.namedItem(name);
  let editing = null;
  let invoker = null;
  let busy = false;
  async function request(path = '', options = {}) {
    const reply = await fetch('/api/opds/connections' + path, options);
    const data = await reply.json();
    if (!reply.ok) throw Error(data.error || '私人书目暂时不可用');
    return data;
  }
  function button(text, action) {
    const control = document.createElement('button'); control.className = 'btn';
    control.textContent = text; control.onclick = action; return control;
  }
  function authFields() {
    const kind = field('auth').value;
    el('private-username').hidden = kind !== 'basic';
    field('username').required = kind === 'basic';
    el('private-secret').hidden = kind === 'none';
    el('private-secret').querySelector('span').textContent = kind === 'bearer' ? '服务器访问令牌' : kind === 'api_key' ? '服务器 API 密钥' : '服务器密码';
    field('secret').required = kind !== 'none' && !editing;
  }
  function showEditor(item, source) {
    if (busy) return;
    editing = item; invoker = source;
    form.reset();
    for (const name of ['name', 'url', 'auth', 'username']) {
      field(name).value = item?.[name] || (name === 'auth' ? 'basic' : '');
    }
    authFields();
    el('private-editor-title').textContent = item ? '修改私人连接' : '添加私人书目';
    for (const id of ['private-list', 'private-add', 'private-refresh', 'public-catalogs']) el(id).hidden = true;
    form.hidden = false; el('private-status').textContent = '';
    field('name').focus();
  }
  function closeEditor() {
    form.reset(); editing = null; form.hidden = true;
    for (const id of ['private-list', 'private-add', 'private-refresh', 'public-catalogs']) el(id).hidden = false;
    (invoker?.isConnected ? invoker : el('private-add')).focus();
  }
  function lock(value) {
    busy = value;
    for (const control of form.querySelectorAll('input,select,button')) control.disabled = value;
  }
  function row(item) {
    const article = document.createElement('article'); article.dataset.connection = item.id;
    const open = document.createElement('a'); open.className = 'btn'; open.textContent = item.name;
    open.href = '/opds?' + new URLSearchParams({url:item.url, connection:item.id, revision:item.revision});
    const address = document.createElement('p'); address.textContent = item.url;
    const actions = document.createElement('div'); actions.className = 'actions';
    const edit = button('修改连接', () => showEditor(item, edit));
    const remove = button('移除连接', () => {
      const note = document.createElement('p'); note.textContent = '仅移除连接，已取回的书和阅读记录继续保留。';
      const cancel = button('取消', () => { note.remove(); actions.replaceChildren(edit, remove); remove.focus(); });
      const confirm = button('确认移除', async () => {
        confirm.disabled = cancel.disabled = true;
        try {
          await request('/' + encodeURIComponent(item.id), {method:'DELETE', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({revision:item.revision})});
          await load(); el('private-status').textContent = '连接已移除，已取回的书继续保留。';
          el('private-add').focus();
        } catch (error) {
          el('private-status').textContent = error.message;
          confirm.disabled = cancel.disabled = false;
        }
      });
      article.append(note); actions.replaceChildren(confirm, cancel); cancel.focus();
    });
    actions.append(edit, remove); article.append(open, address, actions); return article;
  }
  async function load() {
    try {
      const data = await request();
      el('private-list').replaceChildren(...data.items.map(row));
      el('private-status').textContent = data.items.length ? '' : '可添加自己的 OPDS 书目；取回后可从书架离线阅读。';
    } catch (error) { el('private-status').textContent = error.message; }
  }
  el('private-add').onclick = () => showEditor(null, el('private-add'));
  el('private-refresh').onclick = load;
  el('private-cancel').onclick = () => { closeEditor(); load(); };
  field('auth').onchange = () => { field('secret').value = ''; authFields(); };
  form.onsubmit = async event => {
    event.preventDefault(); if (busy) return;
    const values = Object.fromEntries(new FormData(form));
    if (editing) Object.assign(values, {id:editing.id, revision:editing.revision});
    lock(true); el('private-status').textContent = '正在验证书目…';
    try {
      const data = await request('', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(values)});
      field('secret').value = '';
      const item = data.item;
      location.assign('/opds?' + new URLSearchParams({url:item.url, connection:item.id, revision:item.revision}));
    } catch (error) { el('private-status').textContent = error.message; }
    finally { lock(false); }
  };
  window.PrivateOpdsConnections = {load};
})();
