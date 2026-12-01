(() => {
  const el = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const gid = params.get('group');
  const catalog = !gid && params.get('view') === 'search';
  const target = !catalog && !gid && params.has('kind') ? Object.fromEntries(params) : null;
  if (target) {
    target.local = target.local === '1';
    if (params.has('tags')) target.tags = params.getAll('tags');
    delete target.include_hidden;
  }
  const catalogForm = el('catalog-form'), ruleForm = el('rule-form'), ruleDialog = el('rule-dialog');
  const applied = {q:params.get('q') || '', kind:params.get('kind') || '', status:params.get('status') || ''};
  let group = null, page = Math.max(1, parseInt(params.get('page'), 10) || 1);
  let pages = 1, sequence = 0, busy = false, undo = null;
  let ruleRevision, savingRule = false;

  let showHidden = params.get('include_hidden') === '1', arranging = false, moving = null;
  function action(text, click) {
    const button = document.createElement('button');
    button.className = 'btn'; button.type = 'button'; button.textContent = text; button.onclick = click;
    return button;
  }
  function link(text, href) {
    const a = document.createElement('a'); a.className = 'label'; a.href = href; a.textContent = text; return a;
  }
  function row(...children) {
    const div = document.createElement('div'); div.className = 'shelf-row'; div.append(...children); el('rows').append(div); return div;
  }
  function detail(item) {
    if (item.kind === 'manga') {
      if (!item.source || item.key == null || item.key === '') return null;
      const q = editionQuery({source:item.source, id:item.key}, item);
      if (item.local) q.set('catalog', 'local');
      return '/manga_detail?' + q;
    }
    if (item.cached && item.key) return '/novel_detail?' + new URLSearchParams({key:item.key, name:item.title});
    if (item.source && item.url) return '/novel_detail?' + editionQuery({source_uid:item.source,book_url:item.url,name:item.title}, item);
    return null;
  }
  function workLabel(item) {
    const url = detail(item);
    if (url) return link(item.title, url);
    const label = document.createElement('span');
    label.className = 'label';
    const missingFile = item.kind === 'novel' && item.key && !item.cached;
    label.textContent = item.title + (missingFile ? '（本地文件已移除）' : '（缺少版本标识）');
    return label;
  }
  function moveWork(item, position, revision) {
    return change({op:'move', id:gid, item, position, revision}, '已移动到第 ' + position + ' 位');
  }
  function moveHandle(item, position, revision) {
    let origin, dragged = false, drop = null;
    const handle = action('第 ' + position + ' 位', () => {
      if (dragged) { dragged = false; return; }
      moving = {item, revision};
      el('move-title').textContent = '移动「' + item.title + '」';
      el('position').max = group.count; el('position').value = position;
      el('move-dialog').showModal(); el('position').select();
    });
    handle.classList.add('move-handle');
    handle.title = '拖动调整顺序，或点击输入位置';
    handle.onpointerdown = e => {
      if (e.button !== 0) return;
      origin = e.clientY; dragged = false; handle.setPointerCapture(e.pointerId);
    };
    handle.onpointermove = e => {
      if (origin == null || Math.abs(e.clientY - origin) < 5 && !dragged) return;
      dragged = true;
      if (e.clientY > innerHeight - 50) window.scrollBy(0, 24);
      else if (e.clientY < 50) window.scrollBy(0, -24);
      drop?.classList.remove('drop-target');
      drop = document.elementFromPoint(e.clientX, e.clientY)?.closest('.shelf-row[data-position]');
      drop?.classList.add('drop-target');
    };
    handle.onpointerup = () => {
      const to = Number(drop?.dataset.position);
      if (dragged && to && to !== position) moveWork(item, to, revision);
      origin = null; drop?.classList.remove('drop-target'); drop = null;
    };
    handle.onpointercancel = () => {
      origin = null; drop?.classList.remove('drop-target'); drop = null;
    };
    return handle;
  }
  async function request(path, options) {
    try { return await requestJSON(path, options); }
    catch (error) {
      if (error.name === 'HttpError' && !error.data) error.message = '书架响应异常（HTTP ' + error.status + '），请重试。';
      throw error;
    }
  }
  function post(body) {
    return request('/api/shelves', {method:'POST', body});
  }
  function readRule(form) {
    const fields = form.elements;
    return {q:fields.q.value, kind:fields.kind.value, status:fields.status.value};
  }
  function fillRule(form, rule) {
    for (const key of ['q','kind','status']) form.elements[key].value = rule[key] || '';
  }
  function describeRule(rule) {
    const label = (key) => Array.from(catalogForm.elements[key].options)
      .find(option => option.value === (rule[key] || ''))?.textContent;
    return [rule.q, label('kind'), label('status')].filter(Boolean).join(' · ');
  }
  function report(error) {
    el('notice').textContent = error.message; el('notice').dataset.error = '';
    el('retry').hidden = false;
  }
  function pageInfo(data) {
    page = data.page; pages = data.pages;
    el('pages').hidden = pages <= 1; el('page').textContent = page + ' / ' + pages;
    el('prev').disabled = page <= 1; el('next').disabled = page >= pages;
  }
  const importedNovelKey = /^local_[0-9a-f]{64}$/;
  function catalogEdition(item) {
    // Shelf tags are reader-editable search fields. Only the catalog's attributed evidence can be evaluated.
    const evidence = {content_topics:item.content_topics};
    if (item.kind === 'manga') return ContentAdvisories.work('manga', item.source, item.key, evidence);
    if (item.kind !== 'novel') return null;
    const keyOnly = (item.source === undefined || item.source === '') && (item.url === undefined || item.url === '');
    if (item.source === 'local' || keyOnly) {
      return ContentAdvisories.work('novel', 'local', item.key, evidence);
    }
    return ContentAdvisories.work('novel', item.source, item.url, evidence);
  }
  function catalogLabel(item, edition, entries) {
    if (!edition || !entries.some(other => other !== item && other.kind === item.kind &&
        other.title === item.title && other.author === item.author)) return '';
    if (edition.source === 'local' && importedNovelKey.test(edition.id)) {
      const short = edition.id.slice(6, 14);
      const tied = entries.some(other => other !== item && typeof other.key === 'string' && other.key.startsWith('local_' + short));
      return '本地版本 ' + (tied ? edition.id.slice(6) : short);
    }
    return edition.source + ' · ' + edition.id;
  }
  function displayWorks(data, manual) {
    for (const [index, item] of data.entries.entries()) {
      const format = document.createElement('small');
      const kind = item.kind === 'manga' ? (item.local ? '漫画 · 本地目录' : '漫画') : '小说';
      format.textContent = [kind, item.author].filter(Boolean).join(' · ');
      const entry = row(workLabel(item), format);
      if (catalog) {
        const edition = catalogEdition(item);
        ContentAdvisories.mark(entry, edition, catalogLabel(item, edition, data.entries));
      }
      if (manual) {
        const position = data.offset + index + 1;
        entry.dataset.position = position;
        entry.append(arranging ? moveHandle(item, position, group.revision) :
          action('移出', () => change({op:'remove',id:gid,item}, '已移出分组', item)));
      }
    }
  }
  function displayDirectory(data, message) {
    group = data.group;
    document.title = group.name + ' · 书架分组';
    el('title').textContent = group.name;
    el('management').hidden = group.builtin;
    el('shelf-tools').hidden = false; el('visibility').hidden = false;
    el('visibility').textContent = group.hidden ? '恢复分组显示' : '隐藏分组';
    el('pick').hidden = !data.total; el('pick').disabled = false;
    el('edit-rule').hidden = el('group-rule').hidden = !group.rule;
    if (group.rule) el('group-rule').textContent = '智能分组 · 自动收录 · ' + describeRule(group.rule);
    el('arrange').hidden = !!group.rule || group.count < 2 || !!el('search').value;
    if (el('arrange').hidden) arranging = false;
    el('arrange').textContent = arranging ? '完成排列' : '排列作品';
    el('arrange').setAttribute('aria-pressed', String(arranging));
    el('undo').hidden = !!group.rule || !undo;
    displayWorks(data, !group.rule);
    pageInfo(data);
    const empty = group.rule ? '暂无符合规则的作品，书目或阅读状态变化后会自动更新。' : '分组为空，可在作品详情中加入。';
    el('notice').textContent = message || (data.total ? '共 ' + data.total + ' 部' : (el('search').value ? '没有匹配的作品' : empty));
  }
  async function load(message = '') {
    const token = ++sequence;
    el('retry').hidden = true; el('picked').hidden = true; el('pick').disabled = true;
    delete el('notice').dataset.error;
    el('notice').textContent = '正在读取…';
    try {
      if (catalog) {
        const data = await request('/api/shelves/search?' + new URLSearchParams({...applied, page}));
        if (token !== sequence) return;
        el('rows').replaceChildren();
        pageInfo(data);
        displayWorks(data, false);
        el('notice').textContent = data.total ? '共 ' + data.total + ' 部' : '没有匹配的作品，可调整搜索条件。';
      } else if (gid) {
        const data = await request('/api/shelves/' + encodeURIComponent(gid) + '?' +
          new URLSearchParams({q:el('search').value,page:String(page)}));
        if (token !== sequence) return;
        el('rows').replaceChildren();
        displayDirectory(data, message);
      } else {
        const identity = new URLSearchParams();
        if (target) {
          for (const key of ['kind','key','source','url']) {
            if (target[key]) identity.set(key, target[key]);
          }
        }
        if (showHidden) identity.set('include_hidden','1');
        const query = '?' + identity;
        const data = await request('/api/shelves' + query);
        if (token !== sequence) return;
        el('rows').replaceChildren();
        el('hidden-groups').hidden = !data.hidden_count && !showHidden;
        el('hidden-groups').textContent = showHidden ? '收起隐藏分组' : '查看隐藏分组';
        el('hidden-groups').setAttribute('aria-pressed', String(showHidden));
        for (const g of data.groups) {
          if (target && !g.rule) {
            const label = document.createElement('span'); label.className = 'label'; label.textContent = g.name;
            const toggle = action(g.contains ? '已加入' : '加入', () => change({op:g.contains ? 'remove' : 'add',id:g.id,item:target},
              g.contains ? '已从「' + g.name + '」移出' : '已加入「' + g.name + '」'));
            toggle.setAttribute('aria-pressed', String(g.contains)); toggle.setAttribute('aria-label', g.name + (g.contains ? '，已加入' : '，加入'));
            row(label, toggle);
          } else {
            const count = document.createElement('small');
            count.textContent = [g.hidden && '已隐藏', g.rule && '智能分组', target && (g.contains ? '已自动收录' : '按规则自动收录'), g.count + ' 部'].filter(Boolean).join(' · ');
            if (target) {
              const label = document.createElement('span'); label.className = 'label'; label.textContent = g.name;
              row(label, count);
            } else row(link(g.name, '/shelves?' + new URLSearchParams({group:g.id})), count);
          }
        }
        el('notice').textContent = message;
      }
      return true;
    } catch (error) {
      if (token !== sequence) return;
      el('rows').replaceChildren(); el('pages').hidden = true;
      el('management').hidden = el('shelf-tools').hidden = el('group-rule').hidden = el('undo').hidden = true;
      group = null;
      el('rename-form').hidden = true;
      report(error);
    }
  }
  async function change(body, message, removed) {
    if (busy) return;
    busy = true;
    try {
      const result = await post(body);
      if (body.op === 'delete') { location.replace('/shelves'); return; }
      undo = removed ? {item:removed, position:result.removed_position} : null; el('undo').hidden = !undo;
      if (body.op === 'create') el('name').value = '';
      if (body.op === 'rename') el('rename-form').hidden = true;
      await load(message);
    } catch (error) { report(error); }
    finally { busy = false; }
  }
  if (catalog) {
    document.title = '跨书目搜索 · 我的书架';
    el('title').textContent = '跨书目搜索';
    el('catalog-form').hidden = false; el('groups-link').hidden = false;
    fillRule(catalogForm, applied);
    readerChildParent.set('/library', '← 书架', url =>
      url.pathname === '/shelves' && !url.searchParams.has('group') &&
        !url.searchParams.has('kind') && !url.searchParams.has('view') ? '← 分组' : '');
  } else if (gid) {
    el('search').value = params.get('q') || '';
    readerChildParent.set('/shelves', '← 分组', url => {
      if (url.pathname !== '/shelves' || url.searchParams.has('group')) return '';
      if (url.searchParams.get('view') === 'search') return '← 搜索结果';
      return url.searchParams.has('kind') ? '' : '← 分组';
    });
  } else if (target) {
    el('title').textContent = '保存到书架分组'; el('subtitle').hidden = false; el('subtitle').textContent = target.title;
    const work = detail({...target, cached:target.local || !(target.source && target.url)});
    readerChildParent.set(work || '/library', work ? '← 返回作品' : '← 书架', url =>
      ['/novel_detail', '/manga_detail'].includes(url.pathname) ? '← 返回作品' : '');
  } else {
    el('catalog-link').hidden = false;
    readerChildParent.set('/library', '← 书架', url =>
      url.pathname === '/shelves' && url.searchParams.get('view') === 'search' ? '← 搜索结果' : '');
  }
  el('create').hidden = !!gid || catalog; el('search').hidden = !gid;
  function openRule() {
    ruleRevision = group?.revision;
    ruleForm.reset();
    el('rule-title').textContent = catalog ? '保存为智能分组' : '编辑规则';
    el('rule-name-label').hidden = !catalog; el('rule-name').disabled = !catalog;
    el('edit-fields').hidden = catalog; el('save-summary').hidden = !catalog;
    if (catalog) el('save-summary').textContent = '自动收录 · ' + describeRule(readRule(catalogForm));
    else fillRule(ruleForm, group.rule);
    el('rule-error').hidden = el('reload-rule').hidden = true;
    el('submit-rule').disabled = false;
    ruleDialog.showModal();
    (catalog ? el('rule-name') : ruleForm.elements.q).focus();
  }
  el('save-search').onclick = el('edit-rule').onclick = openRule;
  el('cancel-rule').onclick = () => ruleDialog.close();
  ruleDialog.oncancel = event => { if (savingRule) event.preventDefault(); };
  el('reload-rule').onclick = async () => {
    el('reload-rule').disabled = true;
    if (await load()) {
      ruleRevision = group.revision; fillRule(ruleForm, group.rule);
      el('submit-rule').disabled = false; el('reload-rule').hidden = true;
      delete el('rule-error').dataset.error;
      el('rule-error').textContent = '已载入最新规则，请核对后保存。';
    } else el('rule-error').textContent = el('notice').textContent;
    el('reload-rule').disabled = false;
  };
  ruleForm.onsubmit = async event => {
    event.preventDefault();
    if (savingRule || el('submit-rule').disabled) return;
    savingRule = true;
    el('submit-rule').disabled = el('cancel-rule').disabled = true;
    el('rule-error').hidden = true;
    try {
      const result = catalog ?
        await post({op:'create', name:el('rule-name').value, rule:readRule(catalogForm)}) :
        await post({op:'rule', id:gid, revision:ruleRevision, rule:readRule(ruleForm)});
      ruleDialog.close();
      if (catalog) location.assign('/shelves?' + new URLSearchParams({group:result.id}));
      else {
        page = 1; el('search').value = ''; rememberDirectory();
        await load('已保存规则，目录已更新');
      }
    } catch (error) {
      el('rule-error').dataset.error = '';
      el('rule-error').textContent = error.message; el('rule-error').hidden = false;
      el('reload-rule').hidden = catalog || error.status !== 409;
    } finally {
      savingRule = false; el('cancel-rule').disabled = false;
      el('submit-rule').disabled = !el('reload-rule').hidden;
    }
  };
  el('create').onsubmit = e => { e.preventDefault(); change({op:'create',name:el('name').value}, '分组已就绪'); };
  el('rename').onclick = () => { if (group) { el('rename-form').hidden = false; el('new-name').value = group.name; el('new-name').focus(); } };
  el('cancel-rename').onclick = () => { el('rename-form').hidden = true; };
  el('rename-form').onsubmit = e => { e.preventDefault(); change({op:'rename',id:gid,name:el('new-name').value,revision:group.revision}, '已更新名称'); };
  el('delete').onclick = () => { if (group && confirm('删除「' + group.name + '」分组？其中 ' + group.count + ' 部作品的下载和阅读记录将保留。'))
    change({op:'delete',id:gid,revision:group.revision}); };
  el('undo').onclick = () => { if (undo) change({op:'add',id:gid,...undo}, '已放回分组'); };
  el('hidden-groups').onclick = () => {
    showHidden = !showHidden;
    const url = new URL(location.href);
    if (showHidden) url.searchParams.set('include_hidden','1');
    else url.searchParams.delete('include_hidden');
    history.replaceState(null, '', url); load();
  };
  el('visibility').onclick = () => {
    if (group) change({op:'visibility',id:gid,hidden:!group.hidden,revision:group.revision},
      group.hidden ? '已恢复分组显示' : '已从分组列表隐藏，可通过“查看隐藏分组”找回');
  };
  el('arrange').onclick = () => { arranging = !arranging; load(); };
  el('cancel-move').onclick = () => el('move-dialog').close();
  el('move-form').onsubmit = e => {
    e.preventDefault(); el('move-dialog').close();
    if (moving) moveWork(moving.item, el('position').valueAsNumber, moving.revision);
    moving = null;
  };
  el('pick').onclick = async () => {
    const token = sequence;
    el('pick').disabled = true;
    try {
      const data = await request('/api/shelves/' + encodeURIComponent(gid) + '/pick?' + new URLSearchParams({q:el('search').value}));
      if (token !== sequence) return;
      const picked = el('picked'); picked.hidden = false;
      picked.replaceChildren(data.entry ? workLabel(data.entry) : document.createTextNode('没有匹配的作品'));
    } catch (error) { if (token === sequence) el('notice').textContent = error.message; }
    finally { if (token === sequence) el('pick').disabled = false; }
  };
  function rememberDirectory() {
    const query = new URLSearchParams({group:gid});
    if (el('search').value) query.set('q', el('search').value);
    if (page > 1) query.set('page', page);
    history.replaceState(null, '', '/shelves?' + query);
  }
  function turnPage(next) {
    if (catalog) location.assign('/shelves?' + new URLSearchParams({view:'search', ...applied, page:next}));
    else { page = next; rememberDirectory(); load(); }
  }
  el('search').oninput = () => { page = 1; rememberDirectory(); load(); };
  el('prev').onclick = () => { if (page > 1) turnPage(page - 1); };
  el('next').onclick = () => { if (page < pages) turnPage(page + 1); };
  el('retry').onclick = () => load();
  window.addEventListener('pageshow', e => {
    const returning = e.persisted || performance.getEntriesByType('navigation')[0]?.type === 'back_forward';
    if (catalog && returning) fillRule(catalogForm, applied);
    if (e.persisted) load();
  });
  load();
})();
