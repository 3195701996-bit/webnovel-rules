// A bookmark starts with the page's own parent link. A real entry from a known
// parent keeps that URL, including filters. Modified clicks always use the link.
const readerChildParent = (() => {
  const back = document.querySelector('[data-reader-parent]');
  const fallback = back.href, fallbackText = back.textContent;
  const here = new URL(location.href);
  const ref = document.referrer && new URL(document.referrer);
  const navigation = window.navigation;
  const entries = navigation?.entries() || [];
  const previous = entries[(navigation?.currentEntry?.index ?? 0) - 1];
  const isCatalog = url => url.pathname === '/shelves' && url.searchParams.get('view') === 'search';
  let origin, originEntry, selectedEntry;
  if (ref && ref.origin === here.origin) {
    origin = ref;
    if (previous?.url && previous.url.split('#')[0] === ref.href.split('#')[0]) {
      origin = new URL(previous.url);
      originEntry = previous;
      // A catalog GET changes filters or page. Inherit only its recorded parent,
      // never an unrelated history entry that preceded a direct bookmark.
      if (isCatalog(here) && isCatalog(origin)) {
        const saved = previous.getState()?.catalogParent;
        origin = saved && new URL(saved.href);
        originEntry = saved && entries.find(entry => entry.key === saved.key && entry.url === saved.href);
      }
    }
  }
  // LAN HTTP and older browsers may only expose the classic History API.
  // Carry one outgoing catalog link per tab, then retain it on the new entry.
  const classicCatalog = isCatalog(here) && !navigation?.currentEntry;
  if (classicCatalog) {
    let inherited = history.state?.catalogParent;
    try {
      const last = JSON.parse(sessionStorage.getItem('reader.catalogDeparture'));
      if (!inherited && ref && isCatalog(ref) && last?.from === ref.href) inherited = last.to;
    } catch { /* Storage may be disabled. The normal parent link still works. */ }
    if (inherited) origin = new URL(inherited, here);
    addEventListener('pagehide', () => {
      try {
        const from = location.href.split('#')[0];
        sessionStorage.setItem('reader.catalogDeparture', JSON.stringify({from, to: back.href}));
      } catch { /* Storage may be disabled. */ }
    });
  }

  function parentName(url) {
    switch (url.pathname) {
      case '/library':
        if (url.searchParams.get('view') === 'settings') return '返回设置';
        if (url.searchParams.get('tab') === 'favorites') return '返回收藏';
        if (url.searchParams.get('tab') === 'downloaded') return '返回已下载';
        if (url.searchParams.get('tab') === 'recent') return '返回最近阅读';
        return '返回书架';
      case '/': case '/manga': return '返回浏览';
      case '/tasks_page': return '返回下载';
      case '/sources':
        if (['/sources/groups', '/sources/repositories', '/diagnostics'].includes(here.pathname)) return '返回来源管理';
        break;
      case '/manga_detail':
        if (here.pathname === '/manga_inbox') return '返回作品';
        break;
      case '/diagnostics':
        if (here.pathname === '/sources') return '返回运行诊断';
    }
    return '';
  }

  function set(href = fallback, label = fallbackText, localParent = () => '') {
    selectedEntry = null;
    back.href = href;
    back.textContent = label;
    const text = origin?.origin === here.origin && (localParent(origin) || parentName(origin));
    if (text) {
      back.href = origin.href;
      back.textContent = text;
      selectedEntry = originEntry;
    }
    if (isCatalog(here) && navigation?.currentEntry) {
      navigation.updateCurrentEntry({state: {...navigation.currentEntry.getState(),
        catalogParent: text ? {href: back.href, key: selectedEntry?.key} : null}});
    } else if (classicCatalog) {
      history.replaceState({...history.state, catalogParent: back.href}, '');
    }
  }

  document.addEventListener('click', event => {
    if (event.defaultPrevented || !back.contains(event.target) || event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (selectedEntry && selectedEntry.url === back.href) {
      event.preventDefault();
      window.navigation.traverseTo(selectedEntry.key);
    }
  });
  set();
  return {set};
})();
