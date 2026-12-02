function mountRecentChapters(key, request) {
  const dialog = document.querySelector('#recent-chapters');
  const opener = document.querySelector('#recent-chapters-open');
  const status = dialog.querySelector('[role=status]');
  const rows = dialog.querySelector('[data-rows]');
  const start = dialog.querySelector('[data-start]');
  const limit = dialog.querySelector('select');
  const base = '/api/books/' + encodeURIComponent(key);
  let run = 0;

  function render(data) {
    if (!Array.isArray(data.items)) throw Error(data.message || '暂时无法核对书源');
    status.textContent = '本次新发现修订 ' + data.revised + ' 章，新增 ' + data.added +
      ' 章。暂时无法核对 ' + data.unavailable + ' 章。';
    for (const item of data.items) {
      const row = document.createElement('section');
      const title = document.createElement('strong');
      const labels = {revised:'修订', added:'新增', same:'与本地一致', unavailable:'暂时无法核对'};
      title.textContent = item.name + ' · ' + (item.first_seen === false ? '已见' : '') + labels[item.kind];
      row.append(title);
      for (const line of item.kind === 'revised' ?
        ['本地：' + item.before, '书源：' + item.after] : [item.reason]) {
        if (!line) continue;
        const p = document.createElement('p'); p.textContent = line; row.append(p);
      }
      rows.append(row);
    }
  }
  start.onclick = async () => {
    const token = ++run;
    start.disabled = limit.disabled = true;
    rows.replaceChildren();
    status.textContent = '正在与书源核对…';
    try {
      await request(base + '/check-update?mode=recent&limit=' + limit.value, {method:'POST'});
      const deadline = Date.now() + 240000;
      while (token === run && dialog.open) {
        const data = await request(base + '/check-status?mode=recent', {cache:'no-store'});
        if (token !== run || !dialog.open) return;
        if (data.status === 'done') { render(data); return; }
        if (data.status !== 'checking' || Date.now() >= deadline) throw Error(data.message || '请稍后重新复查');
        await new Promise(resolve => setTimeout(resolve, 700));
      }
    } catch (error) { if (run === token) status.textContent = error.message; }
    finally { if (run === token) start.disabled = limit.disabled = false; }
  };
  opener.onclick = () => {
    ++run; start.disabled = limit.disabled = false;
    rows.replaceChildren(); status.textContent = ''; dialog.showModal();
  };
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { ++run; });
}
