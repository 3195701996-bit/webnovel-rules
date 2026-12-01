// The fragment retains the exact entry (including its fragment) across reloads and
// new tabs without putting that return URL in the reader's HTTP request.
function privateReaderLink(href) {
  const url = new URL(href, location.href);
  url.searchParams.set('private', '1');
  url.hash = new URLSearchParams({from: location.pathname + location.search + location.hash});
  return url.href;
}

function bindPrivateReaderLink(link, href, available) {
  const refresh = () => { link.href = privateReaderLink(href); };
  link.hidden = !available;
  refresh();
  link.onfocus = refresh;
  link.onpointerdown = refresh;
  link.onclick = refresh;
}

function bindPrivateReaderExit() {
  const exit = document.getElementById('work-parent');
  const fallback = new URL(exit.href);
  const reader = new URL(location.href);
  if (reader.searchParams.get('private') !== '1') {
    reader.searchParams.set('private', '1');
    history.replaceState(history.state, '', reader);
  }
  const encoded = new URLSearchParams(location.hash.slice(1)).get('from');
  let origin = fallback;
  if (encoded) {
    try {
      const candidate = new URL(encoded, location.origin);
      const fields = fallback.pathname === '/novel_detail' ? ['key'] :
        fallback.pathname === '/manga_detail' ? ['source','id'] : ['id'];
      if (candidate.origin === location.origin && !candidate.username && !candidate.password &&
          candidate.pathname === fallback.pathname &&
          fields.every(k => candidate.searchParams.get(k) === fallback.searchParams.get(k)) &&
          (fallback.searchParams.get('source') === 'local_cbz' ||
            (candidate.searchParams.get('catalog') === 'local') === (fallback.searchParams.get('catalog') === 'local'))) {
        origin = candidate;
      }
    } catch {}
  }
  exit.href = origin.href;
  exit.addEventListener('click', event => {
    if (event.button || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    const navigation = window.navigation;
    const previous = navigation?.entries()[(navigation.currentEntry?.index ?? 0) - 1];
    if (previous?.url === origin.href) history.back();
    else location.replace(origin.href);
  });
}
