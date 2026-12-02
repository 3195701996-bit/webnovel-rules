// Hide previously rendered owner pages on Back, tab restoration and handoff.
(() => {
  const hide = () => { document.documentElement.style.visibility = 'hidden'; };
  function check() {
    if (document.cookie.split(';').some(c => c.trim() === 'wr_borrow_view=1')) {
      hide();
      location.replace('/borrow/');
    } else {
      document.documentElement.style.removeProperty('visibility');
    }
  }
  addEventListener('pagehide', hide);
  addEventListener('pageshow', check);
  addEventListener('storage', e => { if (e.key === 'borrow-view-change') check(); });
  document.addEventListener('visibilitychange', () => document.hidden ? hide() : check());
  check();
})();
