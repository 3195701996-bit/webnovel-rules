// Native links remain usable for a direct visit, new tab or modified click.
(() => {
  if (!document.referrer) return;
  const parent = new URL(document.referrer);
  if (parent.origin !== location.origin || parent.href === location.href) return;
  const back = document.getElementById('work-parent');
  back.href = parent.href;
  back.textContent = parent.pathname === '/library' ? '← 返回书架' : '← 返回上一页';
  back.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (window.navigation?.canGoBack ?? history.length > 1) {
      event.preventDefault();
      history.back();
    }
  });
})();
