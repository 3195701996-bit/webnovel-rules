(() => {
  const el = id => document.getElementById(id);
  const notice = el('notice'), rows = el('read-hits'), pager = el('read-pages');
  const prev = el('read-prev'), next = el('read-next');
  let generation = 0, nextCursor = null, opening = 0;
  el('title').textContent = '跨书目搜索';
  document.title = '已读正文 · 跨书目搜索';
  el('groups-link').hidden = false;
  readerChildParent.set('/library', '← 书架', url =>
    url.pathname === '/shelves' && !url.searchParams.has('view') && !url.searchParams.has('group') ? '← 分组' : '');

  function pageUrl(cursor) {
    const url = new URL(location.href);
    if (cursor) url.searchParams.set('cursor', cursor);
    else url.searchParams.delete('cursor');
    return url;
  }
  function showError(error) {
    notice.textContent = error.message;
    notice.dataset.error = '';
    el('retry').hidden = false;
  }
  function renderHit(item) {
    const li = document.createElement('li'), heading = document.createElement('h2');
    const chapter = document.createElement('p'), excerpt = document.createElement('p');
    const button = document.createElement('button');
    heading.textContent = item.book_title;
    const ordinal = '第' + item.anchor.chapter_index + '章';
    const title = item.anchor.title || '';
    const source = item.source || '本地版本 ' + item.anchor.read_edition.slice(0, 8);
    chapter.textContent = [source, title.replace(/\s/g, '').startsWith(ordinal) ? '' : ordinal, title,
      '第 ' + (item.anchor.paragraph + 1) + ' 段'].filter(Boolean).join(' · ');
    excerpt.textContent = item.excerpt;
    // Style only text already in the preview, even if a future API supplies
    // different context for validation and for display.
    const offset = item.anchor.before.length;
    if (item.excerpt.startsWith(item.anchor.before + item.anchor.quote)) {
      const mark = document.createElement('mark');
      mark.textContent = item.excerpt.slice(offset, offset + item.anchor.quote.length);
      excerpt.replaceChildren(item.excerpt.slice(0, offset), mark, item.excerpt.slice(offset + item.anchor.quote.length));
    }
    button.className = 'btn'; button.type = 'button'; button.textContent = '从这里阅读';
    button.onclick = async () => {
      const ticket = ++opening;
      button.disabled = true; notice.textContent = '正在核对原文…';
      try {
        await readTextLocation.resolve(item.key, item.anchor);
        if (ticket === opening) readTextLocation.open(item.key, item.anchor);
      } catch (error) {
        if (ticket === opening) showError(error);
      } finally { button.disabled = false; }
    };
    li.append(heading, chapter, excerpt, button);
    rows.append(li);
  }
  async function load(restore = false) {
    const ticket = ++generation;
    ++opening;
    const query = new URLSearchParams(location.search), q = query.get('q') || '', cursor = query.get('cursor');
    // The GET form already contains the submitted query. Preserve edits made
    // while scripts load or while the reader is paging through old results.
    nextCursor = null; rows.replaceChildren(); pager.hidden = el('retry').hidden = true;
    delete notice.dataset.error;
    if (!q.trim()) { notice.textContent = ''; return; }
    notice.textContent = '正在搜索已读正文…';
    const args = new URLSearchParams({q});
    if (cursor) args.set('cursor', cursor);
    try {
      // Going back restores exactly the page the reader left, even if reordering
      // the TOC invalidated its cursor. Opening any row always checks it live.
      const snapshot = restore && history.state?.readTextResults;
      const data = snapshot?.query === args.toString() ? snapshot.data :
        await requestJSON('/api/shelves/read-text?' + args, {cache:'no-store'});
      if (ticket !== generation) return;
      if (snapshot?.data !== data) {
        try { history.replaceState({...history.state, readTextResults:{query:args.toString(), data}}, ''); }
        catch { /* The GET URL can still restore a page when history storage is full. */ }
      }
      data.items.forEach(renderHit);
      nextCursor = data.next;
      notice.textContent = (data.items.length ? '本页 ' + data.items.length + ' 处命中。' :
        nextCursor ? '本页没有命中，可继续查找。' : '这一页没有匹配的已读原文。') +
        (data.skipped ? '已略过 ' + data.skipped + ' 项。' : '');
      pager.hidden = !cursor && !nextCursor;
      prev.disabled = !cursor; next.disabled = !nextCursor;
      const number = history.state?.readTextPage || (cursor ? null : 1);
      el('read-page').textContent = number ? '第 ' + number + ' 页' : '';
      prev.textContent = cursor && !history.state?.readTextPrevious ? '返回第一页' : '上一页';
    } catch (error) {
      if (ticket === generation) showError(error);
    }
  }
  next.onclick = async () => {
    if (!nextCursor) return;
    const previous = location.href;
    const page = history.state?.readTextPage || (new URL(previous).searchParams.has('cursor') ? null : 1);
    history.pushState({...history.state, readTextResults:null, readTextPrevious:previous, readTextPage:page && page + 1}, '', pageUrl(nextCursor));
    await load();
    notice.focus();
  };
  prev.onclick = () => {
    if (history.state?.readTextPrevious) history.back();
    else location.assign(pageUrl(null));
  };
  el('retry').onclick = () => {
    if (new URLSearchParams(location.search).has('cursor')) location.assign(pageUrl(null));
    else load();
  };
  addEventListener('popstate', () => load(true));
  addEventListener('pageshow', e => { if (e.persisted) load(true); });
  addEventListener('pagehide', () => { ++generation; ++opening; });
  load(performance.getEntriesByType('navigation')[0]?.type === 'back_forward');
})();
