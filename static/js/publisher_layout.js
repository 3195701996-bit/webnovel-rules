(() => {
  'use strict';

  const opener = document.getElementById('publisher-open');
  const dialog = document.getElementById('publisher-layout');
  const pane = dialog.querySelector('.publisher-page');
  const back = dialog.querySelector('[data-back]');
  const retry = dialog.querySelector('[data-retry]');
  const status = dialog.querySelector('[role=status]');
  const bookPath = '/api/books/' + encodeURIComponent(KEY);
  const linkSelector = 'a[data-document][data-kind]';
  const trail = [];
  let activeRequest;
  let repeat;
  let currentDocument;
  let removingHistoryEntry = false;
  let narrated = false;
  const narration = bindPublicationNarration(KEY,
    (query, intent) => navigate(query, {narration:intent}), tell, revealTarget, () => readerCatalog.rows);

  function tell(message, tryAgain) {
    status.textContent = message;
    repeat = tryAgain;
    retry.hidden = !tryAgain;
  }

  // Create the restricted document before inserting any publication markup.
  const csp = "default-src 'none'; style-src 'unsafe-inline'; img-src " +
    location.origin + bookPath + "/assets/; base-uri 'none'; form-action 'none'";
  const baseStyle = 'html{overflow-wrap:anywhere} body{margin:1rem;line-height:1.6}' +
    'img,svg{max-width:100%;height:auto} pre{white-space:pre-wrap}' +
    ':focus-visible{outline:2px solid Highlight;outline-offset:2px}';
  async function stage(frame, data, signal) {
    frame.title = data.title || '出版正文';
    frame.setAttribute('sandbox', 'allow-same-origin');
    frame.setAttribute('referrerpolicy', 'no-referrer');
    frame.setAttribute('aria-hidden', 'true');
    const loaded = new Promise(resolve => {
      frame.addEventListener('load', resolve, {once:true});
      signal.addEventListener('abort', resolve, {once:true});
    });
    frame.srcdoc = '<!doctype html><html><head><meta charset="utf-8">' +
      '<meta http-equiv="Content-Security-Policy" content="' + csp + '"></head><body></body></html>';
    pane.append(frame);
    await loaded;
    signal.throwIfAborted();
    const doc = frame.contentDocument;
    const style = doc.createElement('style');
    style.textContent = baseStyle + '\n' + data.css;
    doc.head.append(style);
    doc.documentElement.lang = document.documentElement.lang;
    doc.body.innerHTML = data.html;
    // Wait for intrinsic dimensions before restoring a reference's viewport offset.
    const images = Array.from(doc.images, image => {
      image.loading = 'eager';
      if (image.complete) return;
      return new Promise(resolve => {
        image.addEventListener('load', resolve, {once:true});
        image.addEventListener('error', resolve, {once:true});
      });
    });
    await Promise.race([Promise.all(images), new Promise(resolve =>
      signal.addEventListener('abort', resolve, {once:true}))]);
    signal.throwIfAborted();
    return doc;
  }

  function signature(link) {
    return JSON.stringify([link.id, link.dataset.kind, link.dataset.document,
      link.dataset.anchor || '', link.textContent]);
  }

  function departure(link) {
    const links = Array.from(link.ownerDocument.querySelectorAll(linkSelector));
    const rect = link.getBoundingClientRect();
    return {document:currentDocument, index:links.indexOf(link), signature:signature(link),
      kind:link.dataset.kind, top:rect.top, left:rect.left};
  }

  function returnTo(index = trail.length - 1) {
    const origin = trail[index];
    if (origin) navigate({document:origin.document}, {origin, pop:index});
  }

  function follow(event) {
    if (narrated && narration.clicked(event)) return;
    const link = event.target.closest('a');
    if (!link) return;
    event.preventDefault();
    const {kind, document:target, anchor} = link.dataset;
    if (!target || !['note', 'backlink', 'link'].includes(kind)) return;
    if (kind === 'backlink' && trail.length) {
      const note = trail.findLastIndex(item => item.kind === 'note');
      return returnTo(note >= 0 ? note : trail.length - 1);
    }
    navigate({document:target, anchor:anchor || ''}, {push:departure(link)});
  }

  function escape(event) {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    event.preventDefault();
    event.stopPropagation();
    if (trail.length) returnTo();
    else close();
  }

  function revealTarget(target, doc) {
    // EPUBs may conceal footnote asides for readers that open them in popups.
    // Expose only the selected target's ancestors in this view of the document.
    for (let el = target; el && el !== doc.documentElement; el = el.parentElement) {
      if (el.hidden) el.hidden = false;
      if (doc.defaultView.getComputedStyle(el).display === 'none')
        el.style.setProperty('display', 'revert', 'important');
    }
  }

  async function navigate(query, action = {}) {
    activeRequest?.abort();
    if (narrated) narration.leave(!!action.narration?.autoplay);
    const controller = new AbortController();
    activeRequest = controller;
    const frame = document.createElement('iframe');
    tell('正在打开出版正文…');
    try {
      const params = new URLSearchParams(query);
      if (!params.get('anchor')) params.delete('anchor');
      const response = await fetch(bookPath + '/publisher-layout?' + params, {
        cache:'no-store', signal:controller.signal
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw Error(data.error || '无法读取出版原件（HTTP ' + response.status + '）。');
      if (typeof data.document !== 'string' || !data.document || typeof data.anchor !== 'string' ||
          typeof data.html !== 'string' || typeof data.css !== 'string' ||
          (query.chapter_url && data.chapter_url !== query.chapter_url) ||
          (query.document && (data.document !== query.document || data.anchor !== (query.anchor || ''))))
        throw Error('出版位置已变化，请核对原件后重试。');
      controller.signal.throwIfAborted();
      const doc = await stage(frame, data, controller.signal);
      controller.signal.throwIfAborted();
      const origin = action.origin;
      let target = data.anchor ? doc.getElementById(data.anchor) : doc.body;
      if (origin) {
        target = doc.querySelectorAll(linkSelector)[origin.index];
        if (!target || signature(target) !== origin.signature) throw Error('原引用已变化，请核对原件后重试。');
      }
      if (!target) throw Error('找不到出版正文中的目标位置。');
      revealTarget(target, doc);
      doc.addEventListener('click', follow);
      doc.addEventListener('keydown', escape);
      if (origin) trail.length = action.pop;
      if (action.push) trail.push(action.push);
      currentDocument = data.document;
      back.hidden = !trail.length;
      tell('');
      frame.removeAttribute('aria-hidden');
      for (const other of Array.from(pane.children)) {
        if (other !== frame) other.remove();
      }
      if (!target.matches('a[href]')) target.tabIndex = -1;
      target.focus({preventScroll:true});
      if (origin) {
        const rect = target.getBoundingClientRect();
        const win = frame.contentWindow;
        win.scrollBy({top:rect.top - Math.min(origin.top, win.innerHeight - rect.height),
          left:rect.left - Math.min(origin.left, win.innerWidth - rect.width), behavior:'instant'});
      } else if (data.anchor) {
        target.scrollIntoView({block:'start', inline:'nearest', behavior:'instant'});
      } else {
        frame.contentWindow.scrollTo({top:0, left:0, behavior:'instant'});
      }
      if (narrated) await narration.attach(data, doc, controller.signal, action.narration);
    } catch (error) {
      frame.remove();
      if (controller.signal.aborted || !dialog.open) return;
      if (narrated) narration.leave();
      tell(error.message || '无法打开出版正文。', () => navigate(query, action));
    }
  }

  function open(withNarration = false) {
    if (dialog.open || BOOK?.original_format !== 'epub') return;
    narrated = withNarration;
    narration.panel.hidden = !narrated;
    document.getElementById('publisher-heading').textContent = narrated ? '同步旁白' : '出版版式';
    dialog.showModal();
    if (!history.state?.publisherLayout)
      history.pushState({...history.state, publisherLayout:true, publisherNarration:narrated}, '');
    openChapter();
  }

  function openChapter() {
    if (!displayedChapter?.url || !displayedChapter.downloaded) {
      tell('请先打开已下载的 EPUB 章节。', openChapter);
      return;
    }
    navigate({chapter_url:displayedChapter.url});
  }

  function close() {
    activeRequest?.abort();
    narration.leave();
    trail.length = 0;
    currentDocument = null;
    back.hidden = true;
    tell('');
    pane.replaceChildren();
    dialog.close();
    (narrated ? document.getElementById('speech-open') : opener).focus({preventScroll:true});
    narrated = false;
    if (history.state?.publisherLayout && !removingHistoryEntry) {
      removingHistoryEntry = true;
      history.back();
    }
  }

  opener.addEventListener('click', () => open());
  document.getElementById('narration-open').addEventListener('click', () => {
    document.getElementById('novel-speech').close();
    open(true);
  });
  dialog.querySelector('[data-close]').addEventListener('click', close);
  retry.addEventListener('click', () => repeat?.());
  back.addEventListener('click', () => returnTo());
  dialog.addEventListener('keydown', escape);
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    if (trail.length) returnTo();
    else close();
  });
  window.addEventListener('popstate', () => {
    if (removingHistoryEntry) {
      removingHistoryEntry = false;
      if (dialog.open && !history.state?.publisherLayout)
        history.pushState({...history.state, publisherLayout:true, publisherNarration:narrated}, '');
    } else if (!dialog.open) {
      if (history.state?.publisherLayout) open(!!history.state.publisherNarration);
    } else if (!history.state?.publisherLayout) {
      if (!trail.length) return close();
      history.pushState({...history.state, publisherLayout:true, publisherNarration:narrated}, '');
      returnTo();
    }
  });
})();
