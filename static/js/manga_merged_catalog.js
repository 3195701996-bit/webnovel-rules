'use strict';

function mountMergedCatalog(currentWork) {
  const dialog = document.getElementById('merged-catalog');
  const versionDialog = document.getElementById('edition-dialog');
  const find = selector => dialog.querySelector(selector);
  const scope = find('[data-scope]'), missing = find('[data-missing]'), results = find('[data-chapters]');
  const status = find('[role=status]'), refresh = find('[data-refresh]'), pages = find('nav');
  const prev = find('[data-prev]'), next = find('[data-next]'), input = find('input');
  let controller, revision, term = '', offset = 0, nextOffset = null, earlier = [];
  let opener, timer, managing = false;

  function identity(choice) {
    return JSON.stringify([choice.source, choice.key, choice.id, choice.local]);
  }

  function validChapter(row) {
    return typeof row?.label === 'string' && Array.isArray(row.choices) && row.choices.length > 0 &&
      row.choices.every(c => ['source', 'key', 'id', 'title', 'label'].every(k => typeof c?.[k] === 'string' && c[k]) &&
        typeof c.local === 'boolean' && Number.isSafeInteger(c.index) && c.index >= 0);
  }

  function start() {
    clearTimeout(timer);
    controller?.abort();
    controller = new AbortController();
    refresh.hidden = true;
    return controller.signal;
  }

  async function request(at, expected, signal) {
    const work = currentWork();
    const query = new URLSearchParams({source:work.source, key:work.key, local:work.local ? '1' : '0', q:term, offset:at});
    if (expected) query.set('revision', expected);
    const response = await fetch('/api/manga/merged-catalog?' + query, {signal, cache:'no-store'});
    if (response.status === 409) throw Error('目录或关联版本已变动，请刷新合并目录后重新选择。');
    const data = await response.json();
    if (!response.ok) throw Error(data.error || '合并目录读取失败。');
    if (typeof data.revision !== 'string' || !data.revision || !Array.isArray(data.items) || !data.items.every(validChapter) ||
        !Array.isArray(data.editions) || !Number.isSafeInteger(data.total) || data.total < 0 ||
        typeof data.linked !== 'boolean' || (data.next_offset != null &&
          !(Number.isSafeInteger(data.next_offset) && data.next_offset > at && data.items.length > 0))) {
      throw Error('合并目录响应不完整，请重新读取。');
    }
    if (expected && data.revision !== expected) throw Error('目录已变动，请刷新合并目录。');
    return data;
  }

  function failed(error, signal) {
    if (signal.aborted) return;
    revision = null;
    results.replaceChildren(); missing.replaceChildren(); pages.hidden = true;
    status.textContent = error.message;
    refresh.hidden = false;
    scope.textContent = '';
    if (dialog.open && !versionDialog.open) refresh.focus();
  }

  async function read(choice) {
    const signal = start();
    results.inert = true;
    status.textContent = '正在核对所选来源…';
    try {
      const data = await request(offset, revision, signal);
      if (signal.aborted) return;
      const selected = identity(choice);
      const current = data.items.flatMap(row => row.choices).filter(c => identity(c) === selected);
      if (current.length !== 1) throw Error('无法唯一定位所选章节，请刷新合并目录。');
      const target = current[0];
      const query = new URLSearchParams({source:target.source, cid:target.key, title:target.title,
        chapter_id:target.id, pg:'1'});
      if (currentWork().local || target.local || target.source === 'local_cbz') query.set('catalog', 'local');
      history.replaceState({...history.state, mergedReturn:{term, offset, earlier, revision, choice:identity(target)}}, '');
      location.assign('/manga_reader?' + query);
    } catch (error) { failed(error, signal); }
    finally { if (!signal.aborted) results.inert = false; }
  }

  function chapter(row) {
    const details = document.createElement('details'), summary = document.createElement('summary');
    const count = document.createElement('small');
    count.textContent = row.conflict ? '需核对来源' : row.choices.length + ' 个选项';
    const group = row.choices[0].group;
    summary.append(row.label);
    if (group && row.choices.every(c => c.group === group)) summary.append(' · ' + group);
    summary.append(count); details.append(summary);
    for (const c of row.choices) {
      const choice = document.createElement('button'), location = document.createElement('small');
      choice.type = 'button'; choice.className = 'btn merged-choice';
      const local = currentWork().local || c.local || c.source === 'local_cbz';
      choice.dataset.identity = identity(c);
      const source = c.source === 'local_cbz' ? 'CBZ' : c.source;
      location.textContent = [source, local ? '本地目录' : '完整目录', c.group, '原目录第 ' + (c.index + 1) + ' 项']
        .filter(Boolean).join(' · ');
      choice.append(c.title + ' · ' + c.label, location);
      if (row.choices.some(other => other !== c && other.title === c.title && other.source === c.source &&
          other.group === c.group && other.label === c.label)) {
        const identifiers = document.createElement('small');
        identifiers.textContent = '作品 ' + c.key + ' · 章节 ' + c.id;
        choice.append(identifiers);
      }
      choice.onclick = () => read(c);
      details.append(choice);
    }
    return details;
  }

  function describe(data) {
    const mode = currentWork().local ? '本地目录' : '完整目录';
    scope.textContent = data.linked ? mode + ' · ' + data.editions.length + ' 个关联版本'
      : mode + ' · 当前作品尚未关联其他漫画版本。';
    find('form').hidden = !data.linked;
    missing.replaceChildren();
    for (const edition of data.editions.filter(e => !e.available)) {
      const row = document.createElement('p');
      row.append(edition.title + '（' + edition.source + '） · ' + (edition.reason || '目录不可用'));
      if (edition.detail_url) {
        const url = new URL(edition.detail_url, location.origin);
        if (url.origin === location.origin && url.pathname === '/manga_detail') {
          const a = document.createElement('a');
          a.href = url.href; a.textContent = '查看版本详情'; row.append(' ', a);
        }
      }
      missing.append(row);
    }
  }

  async function load(at = 0, trail = [], expected = null, focusResults = false) {
    const signal = start();
    results.replaceChildren(); results.inert = false; missing.replaceChildren(); pages.hidden = true;
    status.textContent = '正在读取合并目录…';
    try {
      const data = await request(at, expected, signal);
      if (signal.aborted) return;
      revision = data.revision; offset = at; earlier = trail; nextOffset = data.next_offset;
      describe(data);
      results.replaceChildren(...data.items.map(chapter));
      status.textContent = data.items.length ? '第 ' + (at + 1) + '–' + (at + data.items.length) + ' 项，共 ' + data.total + ' 项'
        : !data.linked ? '' : term ? '未找到匹配章节。' : '暂无可用章节。';
      pages.hidden = !earlier.length && nextOffset == null;
      prev.disabled = !earlier.length; next.disabled = nextOffset == null;
      if (focusResults) (results.querySelector('summary') || input).focus();
      return true;
    } catch (error) { failed(error, signal); }
  }

  function search() { term = input.value.trim(); load(); }
  find('form').onsubmit = e => { e.preventDefault(); search(); };
  input.oninput = () => {
    start(); revision = null; results.replaceChildren(); pages.hidden = true;
    status.textContent = '正在查找章节…';
    timer = setTimeout(search, 220);
  };
  prev.onclick = () => load(earlier.at(-1), earlier.slice(0, -1), revision, true);
  next.onclick = () => load(nextOffset, [...earlier, offset], revision, true);
  refresh.onclick = () => load(0, [], null, true);
  const openers = document.querySelectorAll('[data-merged-open]');
  async function restore() {
    const saved = history.state?.mergedReturn;
    term = input.value = saved?.term || '';
    if (!saved) { load(); return; }
    const state = {...history.state};
    delete state.mergedReturn;
    history.replaceState(state, '');
    if (!await load(saved.offset, saved.earlier, saved.revision)) return;
    const choice = [...results.querySelectorAll('button')].find(b => b.dataset.identity === saved.choice);
    if (choice) {
      choice.closest('details').open = true;
      choice.focus();
    }
  }

  function sync() {
    if (history.state?.mergedCatalog) {
      if (!dialog.open) {
        dialog.showModal();
        restore();
      } else if (history.state.mergedReturn) {
        restore();
      }
      if (history.state.mergedVersions && !versionDialog.open) {
        const versionButton = document.getElementById('edition-button');
        if (versionButton.hidden) window.showEditionsFor({kind:'manga', ...currentWork()});
        start();
        managing = true;
        versionButton.click();
      } else if (!history.state.mergedVersions && managing && versionDialog.open) {
        versionDialog.close();
      }
    } else {
      if (managing && versionDialog.open) versionDialog.close();
      if (dialog.open) dialog.close();
    }
  }
  for (const button of openers) button.onclick = () => {
    opener = button;
    history.pushState({...history.state, mergedCatalog:true}, '');
    sync();
  };
  find('[data-versions]').onclick = () => {
    history.pushState({...history.state, mergedVersions:true}, '');
    sync();
  };
  find('[data-close]').onclick = () => dialog.close();
  versionDialog.addEventListener('close', () => {
    if (!managing || versionDialog.open) return;
    managing = false;
    if (history.state?.mergedVersions) history.back();
    if (dialog.open) { load(); find('[data-versions]').focus(); }
  });
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    clearTimeout(timer); controller?.abort();
    if (history.state?.mergedCatalog) history.back();
    const entry = opener?.getClientRects().length ? opener : [...openers].find(b => b.getClientRects().length);
    entry?.focus();
  });
  window.addEventListener('popstate', sync);
  window.addEventListener('pageshow', () => {
    if (dialog.open) results.inert = false;
    sync();
  });
}
