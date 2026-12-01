(() => {
  'use strict';
  const api = '/api/edition-links';
  const dialog = document.getElementById('edition-dialog');
  const trigger = document.getElementById('edition-button');
  const panel = dialog.querySelector('[data-panel]');
  const notice = dialog.querySelector('[role=status]');
  const reload = dialog.querySelector('[data-reload]');
  let anchor, group, controller, pendingWrite;

  function reference(row) {
    const work = {kind:row.kind, title:row.title};
    if (row.kind === 'manga') {
      Object.assign(work, {source:row.source, key:row.key});
      if (row.local) work.local = true;
    } else if (row.url) {
      Object.assign(work, {source:row.source, url:row.url});
    } else {
      work.key = row.key;
    }
    return work;
  }

  function routeInfo(row) {
    const work = reference(row);
    if (work.kind === 'manga') {
      const query = new URLSearchParams({source:work.source, id:work.key});
      if (work.local) query.set('catalog', 'local');
      return {href:'/manga_detail?' + query,
        text:[work.local ? '本地目录' : '在线目录', work.source, work.key].join(' · ')};
    }
    const online = work.url && !row.cached && !row.local;
    const query = online ? {source_uid:work.source, book_url:work.url} : {key:row.key};
    return {href:'/novel_detail?' + new URLSearchParams({...query, name:work.title}),
      text:online ? work.source + ' · ' + work.url : '本地书库 · ' + row.key};
  }

  function sameEdition(a, b) {
    if (a.kind !== b.kind) return false;
    if (a.kind === 'novel') {
      return (!!a.key && a.key === b.key) || (!!a.url && a.url === b.url && a.source === b.source);
    }
    return a.key === b.key && IDENTITY_SOURCE(a.source) === IDENTITY_SOURCE(b.source);
  }

  function begin(message = '') {
    controller?.abort();
    controller = new AbortController();
    reload.hidden = true; panel.inert = false; notice.textContent = message;
    return controller.signal;
  }

  function failed(error) {
    notice.textContent = error.message;
    panel.inert = true; reload.hidden = false; reload.focus();
  }

  async function getGroup(work, signal) {
    const query = new URLSearchParams(work);
    if (work.local) query.set('local', '1');
    const data = await requestJSON(api + '?' + query, {signal});
    if (typeof data.revision !== 'string' || !Array.isArray(data.editions)) throw Error('版本资料响应无效');
    return data;
  }

  function button(text, handler, primary = false) {
    const el = document.createElement('button');
    el.type = 'button'; el.className = primary ? 'btn primary' : 'btn'; el.textContent = text;
    el.onclick = handler;
    return el;
  }

  function describe(article, row, index) {
    const title = article.querySelector('h3'), route = article.querySelector('.edition-route');
    title.id = 'edition-title-' + index; route.id = 'edition-route-' + index;
    article.setAttribute('aria-labelledby', title.id);
    article.setAttribute('aria-describedby', route.id);
    title.textContent = row.label || row.title;
    route.textContent = [row.current && '当前版本', row.label && row.title, routeInfo(row).text].filter(Boolean).join(' · ');
  }

  function renderMembers(message = '', focusRow, focusAction) {
    begin(message);
    const link = button('关联版本', () => picker(), true);
    panel.replaceChildren(link);
    let nextFocus = link;
    for (const [index, row] of group.editions.entries()) {
      const article = dialog.querySelector('template[data-member]').content.firstElementChild.cloneNode(true);
      describe(article, row, index);
      const control = key => article.querySelector('[data-' + key + ']');
      control('open').href = routeInfo(row).href;
      control('own').setAttribute('aria-pressed', String(!!row.owned));
      control('prefer').setAttribute('aria-pressed', String(!!row.preferred));
      control('own').onclick = () => save('own', row, {owned:!row.owned});
      control('prefer').onclick = () => save(row.preferred ? 'clear_preferred' : 'prefer', row);
      control('label').onclick = () => editLabel(row);
      control('unlink').hidden = group.editions.length < 2;
      control('unlink').onclick = () => {
        if (confirm('解除「' + (row.label || row.title) + '」与其他版本的关联？\n' + routeInfo(row).text)) save('unlink', row);
      };
      if (focusRow && sameEdition(row, focusRow)) nextFocus = control(focusAction) || link;
      panel.append(article);
    }
    if (focusAction) nextFocus.focus();
  }

  async function load() {
    const signal = begin('正在读取版本…');
    panel.replaceChildren();
    try {
      // A dialog can reopen before the previous save has reached the store.
      await pendingWrite?.catch(() => {});
      if (signal.aborted) return;
      const data = await getGroup(anchor, signal);
      if (signal.aborted) return;
      group = data;
      renderMembers('', null, 'link');
    } catch (error) {
      if (!signal.aborted) failed(error);
    }
  }

  async function save(action, row, extra = {}) {
    const signal = begin('正在保存…');
    panel.inert = true;
    try {
      // Closing the dialog cancels display updates, not a write already sent.
      pendingWrite = requestJSON(api, {method:'POST',
        body:{action, work:reference(row), revision:group.revision, ...extra}});
      const saved = await pendingWrite;
      if (signal.aborted) return;
      const data = row.current || action === 'link' ? saved : await getGroup(anchor, signal);
      if (signal.aborted) return;
      group = data;
      const focusAction = {clear_preferred:'prefer', link:'open', unlink:'open'}[action] || action;
      renderMembers('已保存', row, focusAction);
    } catch (error) {
      if (!signal.aborted) failed(error);
    } finally {
      pendingWrite = null;
    }
  }

  function editLabel(row) {
    begin();
    const form = document.createElement('form'), label = document.createElement('label');
    const input = document.createElement('input'), submit = button('保存名称', null, true);
    label.textContent = '版本名称'; input.value = row.label || ''; label.append(input);
    submit.type = 'submit'; form.append(label, submit);
    input.oninput = () => input.setCustomValidity([...input.value.trim()].length > 120 ? '版本名称最多 120 个字符' : '');
    form.onsubmit = event => { event.preventDefault(); save('label', row, {label:input.value.trim()}); };
    const context = document.createElement('p');
    context.textContent = row.title + ' · ' + routeInfo(row).text;
    panel.replaceChildren(context, form, button('取消', () => renderMembers('', row, 'label')));
    input.focus();
  }

  function picker(term = '', page = 1) {
    begin();
    const back = button('返回作品版本', () => renderMembers('', null, 'link'));
    panel.replaceChildren(back, dialog.querySelector('template[data-picker]').content.cloneNode(true));
    const form = panel.querySelector('form'), input = form.elements.query;
    const results = panel.querySelector('[data-results]'), nav = panel.querySelector('nav');

    async function search(pageNumber, focusResults = false) {
      const query = input.value.trim();
      const signal = begin('正在查找书库…');
      results.replaceChildren(); nav.hidden = true;
      try {
        const params = new URLSearchParams({kind:anchor.kind, q:query, page:pageNumber});
        const data = await requestJSON('/api/shelves/search?' + params, {signal});
        if (signal.aborted) return;
        for (const [index, item] of data.entries.entries()) {
          if (item.kind !== anchor.kind || group.editions.some(row => sameEdition(item, row))) continue;
          const article = document.createElement('article'), title = document.createElement('h3');
          const info = document.createElement('p');
          info.className = 'edition-route'; article.append(title, info); describe(article, item, index);
          article.append(button('选择', () => choose(item, query, data.page)));
          results.append(article);
        }
        notice.textContent = results.childElementCount ? '' : '本页没有可关联的版本。';
        nav.hidden = data.pages <= 1;
        nav.querySelector('[data-page]').textContent = data.page + ' / ' + data.pages;
        for (const [attr, target] of [['prev', data.page - 1], ['next', data.page + 1]]) {
          const step = nav.querySelector('[data-' + attr + ']');
          step.disabled = target < 1 || target > data.pages;
          step.onclick = () => search(target, true);
        }
        if (focusResults) (results.querySelector('button') || input).focus();
      } catch (error) {
        if (!signal.aborted) notice.textContent = '书库搜索失败，请重试。' + error.message;
      }
    }
    form.onsubmit = e => { e.preventDefault(); search(1); };
    input.oninput = () => { begin(); results.replaceChildren(); nav.hidden = true; };
    input.value = term; input.focus(); search(page);
  }

  async function choose(item, term, page) {
    const other = reference(item);
    const signal = begin('正在读取所选版本…');
    const back = button('返回搜索', () => picker(term, page));
    panel.replaceChildren(back); back.focus();
    try {
      const candidate = await getGroup(other, signal);
      if (signal.aborted) return;
      if (candidate.editions.some(member => group.editions.some(row => sameEdition(member, row)))) {
        failed(Error('版本资料已变化，请重新读取后再操作。')); return;
      }
      const selected = candidate.editions.find(row => row.current);
      const context = document.createElement('p');
      context.textContent = [selected?.label, other.title, routeInfo(item).text].filter(Boolean).join(' · ');
      notice.textContent = candidate.editions.length > 1 ? '将同时关联所选版本组的 ' + candidate.editions.length + ' 个版本。' : '';
      const confirmLink = button('确认关联', () => save('link', anchor, {other, other_revision:candidate.revision}), true);
      panel.append(context, confirmLink); confirmLink.focus();
    } catch (error) {
      if (!signal.aborted) notice.textContent = '读取所选版本失败。' + error.message;
    }
  }

  trigger.onclick = () => { dialog.showModal(); load(); };
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  dialog.onclose = () => { if (!dialog.open) controller?.abort(); };
  reload.onclick = load;
  window.showEditionsFor = work => {
    controller?.abort();
    if (dialog.open) dialog.close();
    anchor = work; trigger.hidden = !work;
  };
})();
