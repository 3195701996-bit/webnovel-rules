// Restore the exact source after the list's asynchronous render, including a browser Back.
(() => {
  const list = document.getElementById('source-list');
  const prefix = 'source-rule-';
  const classicKey = 'reader.sourceRuleDeparture';
  let pending = null;

  function restore() {
    if (!pending) return;
    const link = document.getElementById(pending.id);
    if (!link) return;
    link.focus({preventScroll:true});
    if (pending.width === innerWidth && pending.height === innerHeight && Number.isFinite(pending.top)) {
      const rect = link.getBoundingClientRect();
      const top = Math.max(0, Math.min(pending.top, innerHeight - rect.height));
      window.scrollBy({top:rect.top - top, behavior:'instant'});
    } else link.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'});
    if (history.state?.sourceRuleRow) {
      const state = {...history.state};
      delete state.sourceRuleRow;
      history.replaceState(state, '');
    }
    if (!window.navigation?.currentEntry) {
      try { sessionStorage.removeItem(classicKey); } catch { /* The row anchor still works. */ }
    }
    const mode = pending.scrollMode;
    pending = null;
    if (mode) requestAnimationFrame(() => { history.scrollRestoration = mode; });
  }
  function scheduleRestore() {
    if (pending) requestAnimationFrame(restore);
  }
  function resume() {
    const hash = location.hash.slice(1);
    pending = history.state?.sourceRuleRow || null;
    if (!pending && hash.startsWith(prefix)) {
      try { pending = {id:decodeURIComponent(hash)}; } catch { return; }
      if (!window.navigation?.currentEntry) {
        try {
          const previous = JSON.parse(sessionStorage.getItem(classicKey));
          if (previous?.id === pending.id && previous.search === location.search) pending = previous;
        } catch { /* Restore to the named row when storage is unavailable. */ }
      }
    }
    scheduleRestore();
  }
  list.addEventListener('click', e => {
    const link = e.target.closest('.rule-editor-link');
    if (!link || e.button !== 0 || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    const row = {id:link.id, top:link.getBoundingClientRect().top, search:location.search,
      width:innerWidth, height:innerHeight, scrollMode:history.scrollRestoration};
    // The old document offset and the new source row may now be at different places.
    history.scrollRestoration = 'manual';
    history.replaceState({...history.state, sourceRuleRow:row}, '');
    if (!window.navigation?.currentEntry) {
      try { sessionStorage.setItem(classicKey, JSON.stringify(row)); } catch { /* Browser Back retains history.state. */ }
    }
  });
  for (const filter of document.querySelectorAll('.src-filter input,.src-filter select')) {
    filter.addEventListener('input', () => { pending = null; });
  }
  new MutationObserver(scheduleRestore).observe(list, {childList:true});
  window.addEventListener('pageshow', resume);
})();
