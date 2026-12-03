(() => {
  'use strict';
  const root = '/api/rss';
  const homeTitle = 'RSS / Atom 订阅';
  const back = document.getElementById('back');
  const heading = document.getElementById('title');
  const status = document.getElementById('status');
  const retry = document.getElementById('retry');
  const content = document.getElementById('content');
  let current;
  let pendingWrite = Promise.resolve();
  history.scrollRestoration = 'manual';

  function pageURL(feed, unread, entry) {
    const params = new URLSearchParams();
    if (feed) params.set('feed', feed);
    if (unread) params.set('unread', '1');
    if (entry) params.set('entry', entry);
    return '/rss' + (params.size ? '?' + params : '');
  }

  function element(tag, text) {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  }

  function row(title, href, meta) {
    const li = document.createElement('li');
    const a = element('a', title);
    a.href = href;
    li.append(a, element('small', meta));
    return li;
  }

  function date(iso) {
    return iso ? new Date(iso).toLocaleString() : '';
  }

  function counts(feed) {
    return feed.unread + ' 篇未读 · 共 ' + feed.count + ' 篇';
  }

  function setTitle(title) {
    heading.textContent = title;
    document.title = title + ' · ' + (title === homeTitle ? '书架' : homeTitle);
  }

  function message(view, text) {
    if (current === view) status.textContent = text;
  }

  function write(url, options) {
    const request = requestJSON(url, options);
    // A back navigation can arrive while a read mark is still being saved.
    pendingWrite = request.catch(() => {});
    return request;
  }

  function remember(origin = document.activeElement) {
    if (!current?.ready) return;
    const links = [...content.querySelectorAll('.rows a')];
    history.replaceState({...history.state, pages: current.pages, y: scrollY,
      focusRow: links.indexOf(origin), issueLauncher: origin?.id === 'create-issue'}, '');
  }

  function navigate(href, {replace = false, origin} = {}) {
    remember(origin);
    const parent = replace ? history.state?.parent : location.pathname + location.search;
    history[replace ? 'replaceState' : 'pushState']({parent}, '', href);
    show();
  }

  function goUp() {
    if (history.state?.parent === back.pathname + back.search) history.back();
    else navigate(back.href, {replace:true});
  }

  document.addEventListener('click', event => {
    const a = event.target.closest('a');
    if (!a || a.origin !== location.origin || a.pathname !== '/rss' || a.target ||
        event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (a === back) goUp();
    else navigate(a.href, {origin:a});
  });
  window.addEventListener('popstate', () => show());
  window.addEventListener('pagehide', () => { remember(); current?.dispose?.(); });
  window.addEventListener('pageshow', event => { if (event.persisted) show(); });

  async function subscriptions(view) {
    const {feeds} = await requestJSON(root);
    const form = view.panel.querySelector('form');
    const list = view.panel.querySelector('.rows');
    const display = () => {
      list.replaceChildren(...feeds.map(feed => {
        const li = row(feed.title || feed.url, pageURL(feed.id), counts(feed));
        li.append(element('small', feed.url));
        if (feed.error) li.append(element('small', feed.error));
        return li;
      }));
      view.panel.querySelector('.empty').hidden = feeds.length > 0;
      view.panel.querySelector('#create-issue').hidden = !feeds.length;
    };
    display();
    form.onsubmit = async event => {
      event.preventDefault();
      const button = form.querySelector('button');
      if (button.disabled) return;
      message(view, '正在添加订阅…');
      try {
        const {feed, added} = await write(root, {method:'POST', body:{url:form.elements.url.value.trim()},
          button, timeout:55000});
        const index = feeds.findIndex(item => item.id === feed.id);
        if (index < 0) feeds.unshift(feed);
        else feeds[index] = feed;
        form.reset();
        display();
        message(view, added ? '已添加订阅' : '已订阅此地址');
      } catch (error) { message(view, error.message); }
    };
  }

  async function entries(view, pages) {
    const panel = view.panel;
    const list = panel.querySelector('.rows');
    const more = panel.querySelector('.more');
    const filter = panel.querySelector('input');
    const refresh = panel.querySelector('.refresh');
    const fullText = panel.querySelector('.full-text');
    const remove = panel.querySelector('.remove');
    const empty = panel.querySelector('.empty');
    filter.checked = view.unread;
    filter.onchange = () => navigate(pageURL(view.fid, filter.checked), {replace:true});
    let feed;
    let offset = 0;

    function describe(value) {
      feed = value;
      fullText.checked = !!feed.full_text;
      if (view === current) setTitle(feed.title || feed.url);
      panel.querySelector('.summary').textContent = counts(feed);
      panel.querySelector('.meta').textContent = [feed.url,
        feed.updated_at && '更新于 ' + date(feed.updated_at),
        feed.last_checked && '上次检查 ' + date(feed.last_checked)].filter(Boolean).join(' · ');
      panel.querySelector('.error').textContent = feed.error;
    }

    async function appendPage(checkChanges = false) {
      const query = new URLSearchParams({offset, limit:30});
      if (view.unread) query.set('unread', '1');
      const result = await requestJSON(view.feedPath + '/entries?' + query);
      if (current !== view) return;
      // A second reader may change the unread set while this list stays open.
      if (checkChanges && view.unread &&
          (result.feed.unread !== feed.unread || result.feed.updated_at !== feed.updated_at)) {
        remember();
        await show('', {...history.state, pages:view.pages + 1});
        return;
      }
      describe(result.feed);
      for (const item of result.items) {
        const meta = [item.read ? '已读' : '未读', item.has_audio && '音频附件', item.author, date(item.published)].filter(Boolean);
        list.append(row(item.title || '无标题文章', pageURL(view.fid, view.unread, item.id), meta.join(' · ')));
      }
      offset = result.next_offset;
      view.pages++;
      more.hidden = offset === null;
      empty.hidden = !!list.children.length;
      empty.textContent = view.unread ? '没有未读文章' : '这个订阅暂时没有文章';
    }

    function busy(value) {
      more.disabled = refresh.disabled = remove.disabled = fullText.disabled = value;
    }

    more.onclick = async () => {
      busy(true);
      message(view, '正在加载更多文章…');
      try {
        await appendPage(true);
        message(view, '');
      } catch (error) { message(view, error.message); }
      finally { busy(false); }
    };
    fullText.onchange = async () => {
      const enabled = fullText.checked;
      busy(true);
      message(view, enabled ? '正在为此订阅补取原文…' : '');
      try {
        const result = await write(view.feedPath + '/full-text', {method:'POST', body:{enabled}, timeout:30000});
        if (view === current) await show(result.feed.full_text ? '已开启，后续刷新会继续补取。' : '已关闭，已缓存的全文仍可阅读。');
      } catch (error) {
        fullText.checked = !!feed.full_text;
        message(view, error.message);
      } finally { busy(false); }
    };
    refresh.onclick = async () => {
      busy(true);
      message(view, '正在刷新订阅…');
      try {
        await write(view.feedPath + '/refresh', {method:'POST', timeout:55000});
        if (view === current) {
          remember();
          await show('已刷新订阅');
        }
      } catch (error) {
        if (error.data?.feed) describe(error.data.feed);
        message(view, '刷新失败，仍可阅读已缓存的文章。' + (error.data?.feed?.error ? '' : error.message));
      } finally { busy(false); }
    };
    remove.onclick = async () => {
      if (!window.confirm('删除「' + (feed.title || feed.url) + '」及其已缓存的文章？')) return;
      busy(true);
      try {
        await write(view.feedPath, {method:'DELETE'});
        if (view === current) goUp();
      } catch (error) { message(view, error.message); }
      finally { busy(false); }
    };

    // Rebuild from zero on return. Marking an article read changes every later
    // offset in an unread-only result, including the next page boundary.
    do { await appendPage(); } while (current === view && offset !== null && view.pages < pages);
  }

  async function article(view) {
    const path = view.feedPath + '/entries/' + encodeURIComponent(view.eid);
    const {entry, feed} = await requestJSON(path);
    if (current !== view) return;
    setTitle(entry.title || '无标题文章');
    const panel = view.panel;
    const meta = panel.querySelector('.meta');
    const toggle = panel.querySelector('.toggle');
    const body = panel.querySelector('.body');
    const paragraphs = entry.text.split(/\r?\n[ \t]*\r?\n/).filter(line => line.trim());
    for (const paragraph of paragraphs) body.append(element('p', paragraph));
    if (!paragraphs.length) body.append(element('p', '此条目没有正文'));
    const original = panel.querySelector('.original');
    try {
      const url = new URL(entry.link);
      if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) {
        original.href = url.href;
        original.hidden = false;
      }
    } catch (_) { /* A link is optional. */ }

    function readState(read) {
      entry.read = read;
      const details = [feed.title, entry.source_label, entry.origin_failed && '未能补取原文', entry.author, date(entry.published), read ? '已读' : '未读'].filter(Boolean);
      meta.replaceChildren(...details.map(value => element('span', value)));
      toggle.textContent = read ? '标为未读' : '标为已读';
    }
    async function mark(read) {
      view.afterPaint = null;
      try {
        const result = await write(path + '/read', {method:'POST', body:{read}, button:toggle});
        readState(result.entry.read);
        message(view, '');
      } catch (error) { message(view, '阅读状态保存失败。' + error.message); }
    }
    readState(entry.read);
    toggle.onclick = () => mark(!entry.read);
    if (entry.has_audio) showRssAudio(panel.querySelector('.audio-attachment'), path + '/audio');
    if (!entry.read && paragraphs.length) view.afterPaint = () => mark(true);
  }

  function afterPaint(view) {
    if (!view?.afterPaint) return;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (current === view && view.panel.isConnected && !document.hidden) view.afterPaint?.();
    }));
  }
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) afterPaint(current);
  });

  async function show(notice = '', saved = history.state || {}) {
    const params = new URLSearchParams(location.search);
    const fid = params.get('feed');
    const eid = fid && params.get('entry');
    const unread = params.get('unread') === '1';
    const issue = !fid && params.get('issue') === '1';
    const template = document.getElementById(eid ? 'article' : fid ? 'entries' : issue ? 'issue' : 'subscriptions');
    const panel = template.content.firstElementChild.cloneNode(true);
    const view = {fid, eid, unread, panel, pages:0, feedPath:root + '/' + encodeURIComponent(fid)};
    current?.dispose?.();
    current = view;
    retry.hidden = true;
    status.hidden = false;
    content.replaceChildren();
    setTitle(issue ? '制作离线期刊' : fid ? (eid ? '订阅文章' : '订阅目录') : homeTitle);
    back.href = eid ? pageURL(fid, unread) : fid || issue ? '/rss' : '/discovery-feed';
    back.textContent = eid ? '← 返回文章列表' : fid || issue ? '← 我的订阅' : '← 发现订阅';
    status.textContent = '正在读取…';
    try {
      await pendingWrite;
      if (view !== current) return;
      if (eid) await article(view);
      else if (fid) await entries(view, saved.pages || 1);
      else if (issue) await mountRssIssue(view, root);
      else await subscriptions(view);
      if (view !== current) return;
      content.replaceChildren(panel);
      status.textContent = notice;
      status.hidden = issue;
      view.ready = true;
      const links = panel.querySelectorAll('.rows a');
      const launcher = saved.issueLauncher && panel.querySelector('#create-issue:not([hidden])');
      const focus = launcher || links[Math.min(saved.focusRow, links.length - 1)] || heading;
      focus.focus({preventScroll:true});
      window.scrollTo({top:saved.y || 0, behavior:'instant'});
      afterPaint(view);
    } catch (error) {
      if (view !== current) return;
      status.textContent = error.message;
      retry.hidden = false;
    }
  }
  retry.onclick = () => show();
  show();
})();
