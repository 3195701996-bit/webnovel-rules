// Only apply writes. Every chapter button is bound to the preview that displayed it.
function bindReadingPosition(localWork, reloadDetail) {
  const opener = document.getElementById('recover-position-open');
  const dialog = document.getElementById('recover-position');
  const el = selector => dialog.querySelector(selector);
  const search = el('[data-search]'), confirm = el('[data-confirm]');
  const status = el('[role=status]'), results = el('[data-results]');
  const freshPage = () => ({query:'', offsets:[0], next:null});
  let historyPage, chapterPage, previous, preview, chosen, pending, writing = false;
  let work = localWork;

  function clearReview() {
    chosen = preview = null;
    confirm.hidden = true;
    confirm.reset();
    el('[data-apply]').disabled = true;
    el('[data-back-chapters]').hidden = true;
  }

  function historyDetails(row) {
    const block = document.createElement('div');
    if (!row) {
      block.textContent = '尚无阅读位置';
      return block;
    }
    const title = document.createElement('strong'), position = document.createElement('p');
    const stamp = document.createElement('small');
    title.textContent = row.title;
    position.textContent = [row.chapter, row.position].filter(Boolean).join(' · ');
    const date = Number(row.updated_at) > 0 ? new Date(row.updated_at * 1000).toLocaleString() : '';
    stamp.textContent = date ? '更新于 ' + date : '';
    const identity = document.createElement('details'), label = document.createElement('summary');
    label.textContent = '版本标识';
    identity.append(label, document.createTextNode([row.work.source, row.work.key].filter(Boolean).join(' · ')));
    block.append(title, position, stamp, identity);
    return block;
  }

  function chapterLabel(chapter) {
    return '目录第 ' + chapter.index + ' 项 · ' + chapter.name;
  }

  function chooseChapter(chapter) {
    chosen = chapter;
    confirm.reset();
    el('[data-apply]').disabled = true;
    confirm.elements.position[1].disabled = !chapter.can_keep_position;
    el('[data-unavailable]').hidden = chapter.can_keep_position;
    el('[data-chosen]').textContent = '目标章节 · ' + chapterLabel(chapter);
    status.textContent = '';
    el('[data-picker]').hidden = true;
    el('[data-back-chapters]').hidden = false;
    confirm.hidden = false;
    confirm.querySelector('h3').focus();
  }

  function choiceRow(detail, label, onClick) {
    const article = document.createElement('article'), button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.onclick = onClick;
    article.append(detail, button);
    return article;
  }

  function chapterRow(chapter, suggested) {
    const name = document.createElement('p');
    name.textContent = (suggested ? '建议章节 · ' : '') + chapterLabel(chapter);
    return choiceRow(name, '选择此章', () => chooseChapter(chapter));
  }

  async function loadPage() {
    if (writing) return;
    pending?.abort();
    const controller = pending = new AbortController();
    const page = previous ? chapterPage : historyPage;
    const action = previous ? 'preview' : 'history';
    const offset = page.offsets.at(-1);
    const payload = {work, query:page.query, offset, limit:20};
    if (previous) payload.previous = previous;
    clearReview();
    results.replaceChildren();
    el('[data-compare]').hidden = el('[data-picker]').hidden = el('[data-retry]').hidden = true;
    el('[data-back-history]').hidden = !previous;
    status.textContent = previous ? '正在读取本版本的目录和进度…' : '正在查找旧版本的阅读记录…';
    try {
      const data = await requestJSON('/api/reading-position/' + action, {
        method:'POST', body:payload, signal:controller.signal});
      if (controller.signal.aborted || !dialog.open) return;
      if (!data.ok) throw Error(data.error || '读取失败');
      const fragment = document.createDocumentFragment();
      const rows = previous ? data.chapters : data.items;
      if (previous) {
        if (data.revision == null || !data.old) throw Error('缺少可核对的阅读位置');
        preview = data;
        el('[data-old]').replaceChildren(historyDetails(data.old));
        el('[data-current]').replaceChildren(historyDetails(data.current));
        el('[data-compare]').hidden = false;
        const suggested = data.suggestion;
        if (suggested && !offset && !page.query && !rows.some(c => c.id === suggested.id)) {
          fragment.append(chapterRow(suggested, true));
        }
        for (const chapter of rows) fragment.append(chapterRow(chapter, chapter.id === suggested?.id));
      } else {
        for (const old of rows) {
          fragment.append(choiceRow(historyDetails(old), '选择此旧版本', () => {
            previous = old.work;
            chapterPage = freshPage();
            loadPage();
          }));
        }
      }
      results.replaceChildren(fragment);
      page.next = data.next_offset;
      const subject = previous ? '章' : '条记录';
      el('[data-phase]').textContent = previous ? '选择本版本的目标章节' : '选择旧版本的阅读记录';
      el('[data-label]').textContent = previous ? '查找章节' : '查找旧版本';
      search.elements.query.value = page.query;
      el('[data-count]').textContent = rows.length
        ? '显示 ' + (offset + 1) + '–' + (offset + rows.length) + '，共 ' + data.total + ' ' + subject
        : (previous ? '没有符合条件的章节。' : '没有符合条件的旧阅读记录。');
      el('nav').hidden = page.offsets.length === 1 && page.next == null;
      el('[data-prev]').disabled = page.offsets.length === 1;
      el('[data-next]').disabled = page.next == null;
      el('[data-picker]').hidden = false;
      status.textContent = '';
      el('[data-phase]').focus();
    } catch (error) {
      if (controller.signal.aborted || !dialog.open) return;
      status.textContent = error.message;
      el('[data-retry]').hidden = false;
      el('[data-retry]').focus();
    }
  }

  search.onsubmit = event => {
    event.preventDefault();
    const page = previous ? chapterPage : historyPage;
    page.query = search.elements.query.value.trim();
    page.offsets = [0];
    loadPage();
  };
  el('[data-next]').onclick = () => {
    const page = previous ? chapterPage : historyPage;
    if (page.next != null) { page.offsets.push(page.next); loadPage(); }
  };
  el('[data-prev]').onclick = () => {
    const page = previous ? chapterPage : historyPage;
    if (page.offsets.length > 1) { page.offsets.pop(); loadPage(); }
  };
  el('[data-back-history]').onclick = () => { previous = null; loadPage(); };
  el('[data-back-chapters]').onclick = el('[data-retry]').onclick = loadPage;
  confirm.onchange = () => { el('[data-apply]').disabled = !confirm.elements.position.value; };
  confirm.onsubmit = async event => {
    event.preventDefault();
    const position = confirm.elements.position.value;
    if (writing || !chosen || !preview || !position || (position === 'previous' && !chosen.can_keep_position)) return;
    const body = {work, previous, revision:preview.revision, chapter_id:chosen.id, position};
    writing = true;
    clearReview();
    el('[data-close]').disabled = true;
    el('[data-back-history]').hidden = true;
    status.textContent = '正在核对并保存续读位置…';
    try {
      const data = await requestJSON('/api/reading-position/apply', {method:'POST', body});
      if (!data.ok) throw Error(data.error || '无法确认保存结果');
      el('[data-compare]').hidden = true;
      status.textContent = '已更新本版本的续读位置。' + chapterLabel(data);
      if (!body.work.catalog) reloadDetail();
    } catch (error) {
      status.textContent = (error.status === 409 ? '阅读记录或目录已变化。' : error.message + '。') + '请重新核对后选择。';
      el('[data-compare]').hidden = true;
      el('[data-retry]').hidden = el('[data-back-history]').hidden = false;
    } finally {
      writing = false;
      el('[data-close]').disabled = false;
      (el('[data-retry]').hidden ? el('[data-close]') : el('[data-retry]')).focus();
    }
  };
  opener.onclick = () => {
    previous = null;
    historyPage = freshPage();
    dialog.showModal();
    loadPage();
  };
  el('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('cancel', event => { if (writing) event.preventDefault(); });
  dialog.addEventListener('close', () => { if (!dialog.open) pending?.abort(); });
  return (title, visible, sourceTarget = null) => {
    const target = sourceTarget || localWork;
    if (dialog.open && (work.key !== target.key || !visible)) dialog.close();
    work = target;
    opener.hidden = !visible;
    const label = sourceTarget ? '从其他版本迁入阅读位置' : '找回其他版本的阅读位置';
    opener.textContent = el('#recover-position-heading').textContent = label;
    el('[data-target]').textContent = sourceTarget
      ? title + ' · ' + sourceTarget.catalog.source_uid + '。下载这个版本后可从所选位置继续阅读。'
      : '本版本 · ' + title;
  };
}
