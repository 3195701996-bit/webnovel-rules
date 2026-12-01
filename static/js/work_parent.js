// Native links remain usable for a direct visit, new tab or modified click.
(() => {
  const back = document.getElementById('work-parent');
  if (!back || !document.referrer) return;
  const parent = new URL(document.referrer);
  if (parent.origin !== location.origin || parent.href === location.href) return;
  // A reader opened from a bookmark can navigate up to its catalog. The catalog's
  // own parent remains the shelf or browse page, even after a reload there.
  if (parent.pathname === '/manga_reader' || parent.pathname.startsWith('/reader/')) return;
  back.href = parent.href;
  const workDetail = location.pathname.startsWith('/reader/') && parent.pathname === '/novel_detail';
  const fromMindMap = back.hasAttribute('data-reader-back') && location.pathname.startsWith('/reader/') &&
    parent.pathname === '/books/' + location.pathname.slice('/reader/'.length) + '/notes/mind-map';
  const label = fromMindMap ? '返回思维导图' :
    parent.pathname === '/library' ? '返回书架' : workDetail ? '返回作品目录' : '返回上一页';
  if (back.hasAttribute('data-reader-back')) {
    back.setAttribute('aria-label', label);
    back.title = label;
  } else back.textContent = '← ' + label;
  back.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (window.navigation?.canGoBack ?? history.length > 1) {
      event.preventDefault();
      history.back();
    }
  });
})();
