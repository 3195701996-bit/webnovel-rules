(function (root) {
  'use strict';

  const kinds = new Map([['literal', '逐字替换'], ['line', '整行等于'], ['line_prefix', '整行以指定文字开头']]);
  function unpack(data) {
    if (!data || data.version !== 1 || !Array.isArray(data.rules)) throw Error('需要 version 为 1 且含 rules 数组的 JSON');
    return data.rules.map((row, i) => {
      if (!row || Object.keys(row).length !== 3 || !kinds.has(row.kind) || typeof row.find !== 'string' || typeof row.replace !== 'string') {
        throw Error('第 ' + (i + 1) + ' 条的类型、查找文字或替换文字无效');
      }
      return {kind: row.kind, find: row.find, replace: row.replace};
    });
  }
  function check(rules) {
    if (rules.length > 128) throw Error('最多可保存 128 条规则');
    const seen = new Map();
    for (const [i, row] of rules.entries()) {
      const n = '第 ' + (i + 1) + ' 条';
      if (!row.find.length) throw Error(n + '缺少查找文字');
      for (const value of [row.find, row.replace]) {
        if ([...value].length > 4096 || /[\0\uD800-\uDFFF]/u.test(value)) throw Error(n + '文字超过 4096 字或含无效字符');
      }
      if (row.kind !== 'literal' && /[\r\n]/.test(row.find)) throw Error(n + '整行匹配的查找文字不能含换行');
      if (row.kind !== 'line_prefix' && row.find === row.replace) throw Error(n + '替换前后相同，规则无效');
      const id = JSON.stringify([row.kind, row.find]);
      if (seen.has(id)) throw Error(n + '与第 ' + seen.get(id) + ' 条匹配条件重复或冲突');
      seen.set(id, i + 1);
    }
  }
  root.mountNovelCleaningRules = function ({path, request, invalidate, onReturn}) {
    const dialog = document.getElementById('clean-rules');
    const get = selector => dialog.querySelector(selector);
    const editor = get('[data-editor]'), rows = get('[data-rows]'), file = get('input[type=file]');
    const status = get('[data-status]'), scope = get('[data-scope]'), review = get('[data-review]');
    const add = get('[data-add]'), save = get('[data-save]'), back = get('[data-back]'), read = get('[data-read]');
    let saved = null, draft = [], pending = null, busy = false, stale = false, generation = 0, saving = false;
    const changed = () => saved && JSON.stringify(draft) !== JSON.stringify(saved.rules);
    const scopeText = data => data.scope_label + (data.scope === 'source' ? '（同源书共用规则）' : '（规则仅对本书生效）');
    function sync() {
      editor.disabled = busy || !saved || !!pending;
      save.disabled = busy || !!pending || stale || !changed();
      read.disabled = busy || !!pending;
      back.disabled = saving;
    }
    function setDraft(rules) {
      draft = rules.map(row => ({...row}));
      rows.replaceChildren();
      draft.forEach(addRow);
      sync();
    }
    function addRow(row, i) {
      const group = document.createElement('fieldset');
      const legend = document.createElement('legend');
      legend.textContent = '规则 ' + (i + 1);
      group.append(legend);
      function field(labelText, name, input) {
        const label = document.createElement('label');
        input.value = row[name];
        input.oninput = () => { row[name] = input.value; status.textContent = '草稿有修改'; sync(); };
        label.append(labelText, input); group.append(label);
      }
      const select = document.createElement('select');
      for (const [value, text] of kinds) select.add(new Option(text, value));
      field('匹配方式', 'kind', select);
      field('查找文字', 'find', document.createElement('textarea'));
      field('替换文字', 'replace', document.createElement('textarea'));
      const remove = document.createElement('button');
      remove.type = 'button'; remove.textContent = '删除规则';
      remove.onclick = () => {
        draft.splice(i, 1); setDraft(draft);
        (rows.children[i]?.querySelector('select') || add).focus();
        status.textContent = '已从草稿删除第 ' + (i + 1) + ' 条';
      };
      group.append(remove); rows.append(group);
    }
    function response(data) {
      if (data.ok !== true || !['book', 'source'].includes(data.scope) || !data.scope_label ||
          typeof data.scope_label !== 'string' || typeof data.revision !== 'string' || !data.revision) {
        throw Error(data.error || '规则版本或适用范围无效');
      }
      const rules = unpack(data);
      check(rules);
      return {...data, rules};
    }
    function stage(kind, data, filename) {
      pending = {kind, data};
      const isFile = kind === 'file';
      get('#clean-rules-review-title').textContent = isFile ? '核对导入范围' : '核对已保存版本';
      get('[data-review-note]').textContent = (isFile ? filename + ' · ' : '') + scopeText(isFile ? saved : data) +
        '。载入以下 ' + data.rules.length + ' 条将替换当前 ' + draft.length + ' 条草稿。' +
        (isFile ? '' : '选择继续编辑可保留自己的草稿，下次保存会覆盖这里列出的规则。');
      const list = get('[data-review-list]');
      list.replaceChildren();
      for (const row of data.rules) {
        const li = document.createElement('li');
        li.textContent = kinds.get(row.kind) + ' · ' + row.find + ' → ' + (row.replace || '（移除）');
        list.append(li);
      }
      get('[data-accept]').textContent = isFile ? '确认导入到草稿' : '载入已保存版本';
      get('[data-rebase]').hidden = isFile;
      get('[data-dismiss]').textContent = isFile ? '保留草稿' : '取消核对';
      review.hidden = false; sync(); get('#clean-rules-review-title').focus();
    }
    function resetReview() { pending = null; review.hidden = true; sync(); }
    async function load() {
      const token = ++generation;
      busy = true; sync(); status.textContent = '正在读取规则…';
      try {
        const data = response(await request(path));
        if (token !== generation) return;
        if (saved && saved.revision !== data.revision) { stale = true; invalidate(); }
        if (saved && changed()) {
          stage('server', data);
          status.textContent = '请核对两份规则后选择。';
        } else {
          saved = data; stale = false; scope.textContent = scopeText(data); setDraft(data.rules);
          read.hidden = true; status.textContent = '已读取 ' + draft.length + ' 条规则';
        }
      } catch (error) {
        if (token === generation) { status.textContent = '读取规则失败：' + error.message; read.hidden = false; }
      } finally { if (token === generation) { busy = false; sync(); } }
    }
    add.onclick = () => {
      const row = {kind:'literal', find:'', replace:''};
      draft.push(row); addRow(row, draft.length - 1); sync();
      rows.lastElementChild.querySelector('textarea').focus();
      status.textContent = '已新增草稿规则';
    };
    get('[data-import]').onclick = () => file.click();
    file.onchange = async () => {
      const selected = file.files[0]; file.value = '';
      if (!selected) return;
      const token = ++generation;
      busy = true; sync();
      try {
        const json = new TextDecoder('utf-8', {fatal:true}).decode(await selected.arrayBuffer());
        if (token !== generation) return;
        const data = JSON.parse(json);
        const rules = unpack(data);
        if (Object.keys(data).length !== 2) throw Error('规则文件只接受 version 和 rules 字段');
        check(rules);
        status.textContent = ''; stage('file', {rules}, selected.name);
      } catch (error) { if (token === generation) status.textContent = '导入失败：' + error.message; }
      finally { if (token === generation) { busy = false; sync(); } }
    };
    get('[data-accept]').onclick = () => {
      const {kind, data} = pending;
      if (kind === 'server') { saved = data; stale = false; scope.textContent = scopeText(data); read.hidden = true; }
      resetReview(); setDraft(data.rules); add.focus();
      status.textContent = kind === 'file' ? '已导入草稿，保存规则后生效。' : '已载入最新规则。';
    };
    get('[data-dismiss]').onclick = () => { resetReview(); add.focus(); status.textContent = '已保留当前草稿。'; };
    get('[data-rebase]').onclick = () => {
      saved = pending.data; stale = false; scope.textContent = scopeText(saved); read.hidden = true;
      resetReview(); add.focus(); status.textContent = '已保留草稿，保存前可继续编辑。';
    };
    get('[data-export]').onclick = () => {
      try {
        check(draft);
        const url = URL.createObjectURL(new Blob([JSON.stringify({version:1, rules:draft}, null, 2)], {type:'application/json;charset=utf-8'}));
        const link = document.createElement('a'); link.href = url; link.download = '正文替换规则.json';
        link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
        status.textContent = '已导出当前 ' + draft.length + ' 条规则';
      } catch (error) { status.textContent = '导出失败：' + error.message; }
    };
    save.onclick = async () => {
      if (save.disabled) return;
      try { check(draft); } catch (error) { status.textContent = error.message; return; }
      busy = saving = true; sync(); status.textContent = '正在保存规则…';
      try {
        const result = response(await request(path, {method:'POST', body:{revision:saved.revision, version:1, rules:draft}}));
        if (result.scope !== saved.scope || JSON.stringify(result.rules) !== JSON.stringify(draft)) {
          throw Error('返回的规则与提交内容不一致，请重新读取核对');
        }
        saved = result; read.hidden = true; scope.textContent = scopeText(result); setDraft(result.rules);
        invalidate(); status.textContent = '规则已保存。返回后请核对本书的新预览，再确认清洗。';
      } catch (error) {
        read.hidden = false;
        if (error.status === 409) { stale = true; invalidate(); }
        status.textContent = '保存失败：' + error.message + (stale ? '。请读取已保存版本，核对当前草稿。' : '');
      } finally { busy = saving = false; sync(); }
    };
    function leave() {
      if (saving) return;
      if ((changed() || pending) && !root.confirm('放弃尚未保存的更改，返回本书预览？')) return;
      ++generation; dialog.close(); onReturn();
    }
    read.onclick = load; back.onclick = leave;
    dialog.addEventListener('cancel', event => { event.preventDefault(); leave(); });
    root.addEventListener('beforeunload', event => {
      if (dialog.open && (changed() || pending)) { event.preventDefault(); event.returnValue = ''; }
    });
    return () => {
      saved = null; stale = false; busy = false; read.hidden = true; scope.textContent = '';
      resetReview(); setDraft([]); dialog.showModal(); load();
    };
  };
})(window);
