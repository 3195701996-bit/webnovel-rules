// Display and pronunciation use independent stores and share the literal-rule editor.
function bindNovelAliasEditor(bookKey, apply, {
  prefix = 'novel-alias', storagePrefix = 'reader_aliases:', setting = '显示名',
  labels = ['原文名称', '显示名称']
} = {}) {
  const key = storagePrefix + bookKey;
  const editor = document.getElementById(prefix + '-editor');
  const find = suffix => editor.querySelector('#' + prefix + '-' + suffix);
  const list = find('list'), source = find('source'), display = find('display');
  const master = find('enabled'), save = find('save'), cancel = find('cancel'), status = find('status');
  let editing = null, state = NovelNameAliases.defaults(), active = [];

  function load() {
    const stored = localStorage.getItem(key);
    return stored === null ? NovelNameAliases.defaults() : NovelNameAliases.validate(JSON.parse(stored), labels);
  }
  function clearDraft() {
    editing = null;
    source.value = display.value = '';
    save.textContent = '添加规则';
    cancel.hidden = true;
  }
  function row(rule) {
    const li = document.createElement('li');
    const names = document.createElement('span');
    names.className = 'alias-pair';
    names.textContent = rule.source + ' → ' + rule.display;
    const controls = document.createElement('div');
    const enabled = document.createElement('input');
    enabled.type = 'checkbox';
    enabled.dataset.action = 'enabled';
    enabled.checked = rule.enabled;
    enabled.setAttribute('aria-label', '启用规则：' + rule.source);
    enabled.onchange = () => change(current => {
      lookup(current, rule).enabled = enabled.checked;
    }, enabled.checked ? '已启用规则。' : '已停用规则。', {source:rule.source, action:'enabled'});
    const label = document.createElement('label');
    label.append(enabled, ' 启用');
    controls.append(label);
    function button(action, name, handler) {
      const element = document.createElement('button');
      element.type = 'button';
      element.className = 'btn small';
      element.dataset.action = action;
      element.textContent = name;
      element.onclick = handler;
      controls.append(element);
    }
    button('edit', '编辑', () => {
      editing = rule;
      source.value = rule.source;
      display.value = rule.display;
      save.textContent = '保存修改';
      cancel.hidden = false;
      status.textContent = '';
      source.focus();
    });
    button('remove', '移除', () => change(current => {
      current.rules.splice(current.rules.indexOf(lookup(current, rule)), 1);
    }, '已移除规则。', {source:rule.source, action:'remove'}));
    li.append(names, controls);
    return li;
  }
  function lookup(current, rule) {
    const found = current.rules.find(r => r.source === rule.source);
    if (!found || found.display !== rule.display) throw Error('规则已在其他页面更改，请重新选择。');
    return found;
  }
  function render(next) {
    state = next;
    master.checked = state.enabled;
    list.replaceChildren(...state.rules.map(row));
    find('count').textContent = state.rules.length + ' / 32';
    if (editing && !state.rules.some(r => r.source === editing.source && r.display === editing.display)) clearDraft();
    const pairs = NovelNameAliases.activeRules(state);
    if (JSON.stringify(pairs) !== JSON.stringify(active)) {
      active = pairs;
      apply(active);
    }
  }

  async function change(update, message, focus) {
    const commit = () => {
      const next = load();
      update(next);
      NovelNameAliases.validate(next, labels);
      localStorage.setItem(key, JSON.stringify(next));
      render(next);
      status.textContent = message;
      if (focus) {
        const index = next.rules.findIndex(r => r.source === focus.source);
        const target = list.children[index]?.querySelector('[data-action="' + focus.action + '"]');
        (target || source).focus({preventScroll:true});
      }
      return true;
    };
    try {
      return navigator.locks ? await navigator.locks.request(key, commit) : commit();
    } catch (error) {
      render(state);
      status.textContent = error.name === 'Error' ? error.message : '无法保存本书设置，请检查浏览器本地存储。';
      return false;
    }
  }

  master.onchange = () => {
    const enabled = master.checked;
    change(current => { current.enabled = enabled; }, enabled ? '已启用本书' + setting + '。' : '已停用，规则已保留。');
  };
  find('form').onsubmit = async event => {
    event.preventDefault();
    const original = editing;
    const values = {source:source.value, display:display.value};
    const saved = await change(current => {
      if (original) Object.assign(lookup(current, original), values);
      else current.rules.push({...values, enabled:true});
    }, original ? '已保存修改。' : '已添加规则。');
    if (saved) { clearDraft(); source.focus(); }
  };
  cancel.onclick = () => { clearDraft(); status.textContent = ''; source.focus(); };
  function refresh() {
    try { render(load()); }
    catch { status.textContent = '无法读取本书的' + setting + '设置。'; }
  }
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) refresh();
  });
  refresh();
  return () => active;
}
