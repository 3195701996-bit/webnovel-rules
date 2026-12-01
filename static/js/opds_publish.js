(() => {
  'use strict';
  const endpoint = '/api/opds/publish';
  const el = id => document.getElementById(id);
  let saved = null;
  let selection = new Set();
  let busy = false;
  let needsReview = false;
  let discardDraft = false;
  let query = '';
  let page = 1;
  let secretRevision = null;

  function dirty() {
    return saved && (saved.selected.length !== selection.size ||
      saved.selected.some(id => !selection.has(id)));
  }

  function controls() {
    const locked = busy || needsReview || !saved;
    el('filter').querySelector('button').disabled = locked;
    el('query').disabled = locked;
    el('save').textContent = saved?.enabled ? '保存共享范围' : '启用书目';
    el('save').disabled = locked || (saved.enabled ? !dirty() : !selection.size);
    el('save-scope').hidden = !saved || saved.enabled;
    el('save-scope').disabled = locked || !dirty();
    el('rotate').disabled = locked || dirty();
    el('stop').disabled = locked;
    el('prev').disabled = locked || page <= 1;
    el('next').disabled = locked || page >= saved.pages;
    el('reload').disabled = busy;
    el('works').querySelectorAll('input').forEach(input => { input.disabled = locked; });
    el('count').textContent = saved ? '已选 ' + selection.size + ' 部' + (dirty() ? ' · 待保存' : '') : '';
    el('selection-actions').classList.toggle('pending', Boolean(dirty()));
    el('reload').hidden = !needsReview;
    el('reload').textContent = discardDraft && dirty() ? '载入最新范围并放弃草稿' : '重新载入设置';
  }

  function secret(value = '', revision = null) {
    secretRevision = revision;
    el('password').value = value;
    el('password').type = 'password';
    el('show-password').textContent = '显示密码';
    el('new-password').hidden = !value;
  }

  function connection(enabled, username) {
    el('connection').hidden = !enabled;
    el('username').textContent = enabled ? username : '';
    el('feed').value = enabled ? new URL('/opds/library', location.origin).href : '';
    el('loopback').hidden = !/^(localhost|127\.[\d.]+|\[::1\])$/i.test(location.hostname);
  }

  function row(id, title, description) {
    const label = document.createElement('label');
    label.className = 'pub-work';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = selection.has(id);
    input.addEventListener('change', () => {
      if (input.checked) selection.add(id);
      else selection.delete(id);
      controls();
    });
    const text = document.createElement('span');
    text.append(title);
    const detail = document.createElement('small');
    detail.textContent = description;
    text.append(detail);
    label.append(input, text);
    return label;
  }

  function render(data) {
    const works = data.items.map(item => row(item.id, item.title, [
      item.author, item.kind === 'manga' ? '漫画' : '小说', item.format.toUpperCase(),
      item.available ? '' : '下载到本地后出现在书目中'
    ].filter(Boolean).join(' · ')));
    for (const id of data.missing_selected || []) {
      works.push(row(id, '已移出书库的版本 ' + id.slice(0, 10), '取消勾选可从共享范围移除'));
    }
    el('works').replaceChildren(...(works.length ? works : [query ? '没有匹配的作品' : '书库里还没有可选作品']));
    el('pages').hidden = data.pages <= 1;
    el('page-count').textContent = '第 ' + page + ' / ' + data.pages + ' 页';
    connection(data.enabled, data.username);
  }

  async function load(requestedPage, term, reset = false, message = '') {
    busy = true;
    controls();
    try {
      const args = new URLSearchParams({page: requestedPage, q: term});
      const data = await window.requestJSON(endpoint + '?' + args);
      if (!data.ok || !Array.isArray(data.selected) || !Array.isArray(data.items)) throw new Error('书目数据不完整');
      if (secretRevision !== null && data.revision !== secretRevision) secret();
      if (!reset && dirty() && saved.revision !== data.revision) {
        needsReview = true;
        discardDraft = true;
        el('notice').textContent = '发布设置已在别处修改。重新载入后，请核对共享范围。';
        return;
      }
      const changedAfterWrite = message && saved.revision !== data.revision;
      if (reset || !saved || saved.revision !== data.revision) selection = new Set(data.selected);
      saved = data;
      query = term;
      page = data.page;
      needsReview = false;
      discardDraft = false;
      render(data);
      el('notice').textContent = changedAfterWrite ? '发布设置随后在别处修改，页面已显示最新范围。' :
        message || (data.enabled ? '书目已启用' : '书目尚未启用');
    } catch (error) {
      needsReview = true;
      el('notice').textContent = (message ? message + '。' : '') + '读取书目失败。' + error.message;
    } finally {
      busy = false;
      controls();
    }
  }

  async function write(action) {
    if (busy || needsReview || !saved) return;
    busy = true;
    controls();
    const enable = action === 'save' || action === 'rotate';
    const selected = action === 'save' || action === 'scope' ? [...selection] : saved.selected;
    const body = {revision: saved.revision, enabled: enable, selected, rotate: action === 'rotate'};
    try {
      const data = await window.requestJSON(endpoint, {method: 'POST', body});
      if (!data.ok || typeof data.revision !== 'string') throw new Error('未收到保存回执');
      let message = '共享范围已保存';
      if (data.password) message = '新密码已生成，请保存到阅读器';
      if (action === 'stop') message = '已停止发布';
      if (action === 'scope') message = '已保存选择，书目尚未启用';
      if (!enable || data.password) secret(data.password || '', data.password ? data.revision : null);
      else if (secretRevision !== null) secretRevision = data.revision;
      saved = {...saved, revision: data.revision, selected, enabled: enable};
      selection = new Set(selected);
      connection(enable, saved.username);
      await load(page, query, true, message);
    } catch (error) {
      // A dropped reply can follow a successful write. Read before another write.
      needsReview = true;
      secret();
      discardDraft = error.status === 409;
      el('notice').textContent = error.status === 409 ?
        '书库或发布设置已更改。重新载入后，请核对共享范围。' :
        '请重新载入以核对发布状态。' + error.message;
    } finally {
      busy = false;
      controls();
    }
  }

  el('filter').addEventListener('submit', event => {
    event.preventDefault();
    if (!busy && !needsReview) load(1, el('query').value.trim());
  });
  el('next').onclick = () => load(page + 1, query);
  el('prev').onclick = () => load(page - 1, query);
  el('reload').onclick = () => load(page, query, needsReview && discardDraft);
  el('save').onclick = () => write('save');
  el('save-scope').onclick = () => write('scope');
  el('rotate').onclick = () => {
    if (window.confirm('重新生成后，已连接的阅读器需要输入新密码。继续生成？')) write('rotate');
  };
  el('stop').onclick = () => {
    const draft = dirty() ? '本页尚未保存的勾选将放弃。' : '';
    if (window.confirm('停止后，已连接的阅读器将无法打开书目或取书。' + draft + '停止发布？')) write('stop');
  };
  el('show-password').onclick = () => {
    const reveal = el('password').type === 'password';
    el('password').type = reveal ? 'text' : 'password';
    el('show-password').textContent = reveal ? '隐藏密码' : '显示密码';
  };
  for (const button of document.querySelectorAll('[data-copy]')) {
    button.onclick = async () => {
      const field = el(button.dataset.copy);
      try {
        await navigator.clipboard.writeText(field.value);
        el('notice').textContent = button.dataset.copy === 'feed' ? '已复制书目地址' : '已复制密码';
      } catch {
        if (field === el('password')) {
          field.type = 'text';
          el('show-password').textContent = '隐藏密码';
        }
        field.focus();
        field.select();
        el('notice').textContent = '已选中文本，可使用系统复制功能。';
      }
    };
  }
  window.addEventListener('pagehide', () => secret());
  window.addEventListener('pageshow', event => {
    if (event.persisted) load(page, query);
  });
  window.addEventListener('beforeunload', event => {
    if (dirty()) { event.preventDefault(); event.returnValue = ''; }
  });
  load(1, '');
})();
