(() => {
  const panel = document.getElementById('novel-recap');
  if (!panel) return;
  const endpoint = '/api/books/' + encodeURIComponent(panel.dataset.key) + '/recap';
  const list = panel.querySelector('ol');
  const status = panel.querySelector('[role=status]');
  const retry = panel.querySelector('button');
  let request;

  async function load() {
    request?.abort();
    const controller = request = new AbortController();
    list.replaceChildren();
    if (document.activeElement === retry) panel.querySelector('summary').focus({preventScroll:true});
    retry.hidden = true;
    status.textContent = '正在读取已读片段…';
    try {
      const response = await fetch(endpoint, {cache:'no-store', signal:controller.signal});
      const data = await response.json();
      if (!response.ok || !data.ok || !Array.isArray(data.entries)) throw Error();
      if (!panel.open || controller !== request) return;
      for (const entry of data.entries) {
        const row = document.createElement('li');
        const title = document.createElement('strong');
        const quote = document.createElement('p');
        title.textContent = entry.title;
        quote.textContent = entry.quote;
        row.append(title, quote);
        list.append(row);
      }
      const note = data.note || (data.entries.length ? '已读片段共 ' + data.entries.length + ' 章。' : '还没有可用于回顾的已读片段。');
      status.textContent = [note, data.skipped > 0 ? '已略过 ' + data.skipped + ' 章。' : ''].filter(Boolean).join(' ');
    } catch {
      if (controller.signal.aborted || !panel.open || controller !== request) return;
      status.textContent = '暂时无法读取回顾，请重试。';
      retry.hidden = false;
    }
  }

  retry.addEventListener('click', load);
  panel.addEventListener('toggle', () => {
    if (panel.open) load();
    else {
      request?.abort();
      list.replaceChildren();
      status.textContent = '';
    }
  });
})();
