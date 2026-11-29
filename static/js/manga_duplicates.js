(() => {
  const dialog = document.getElementById('duplicate-pages');
  const status = dialog.querySelector('[role=status]');
  const groups = new Map();
  const results = dialog.querySelector('.duplicates-results');
  const restart = dialog.querySelector('.duplicate-restart');
  let stream, selected = 0, page = 0, occurrence = 0;

  function stop() {
    if (stream) stream.close();
    stream = null;
  }
  function button(label, enabled, click) {
    const element = document.createElement('button');
    element.type = 'button'; element.textContent = label; element.disabled = !enabled;
    element.onclick = click; return element;
  }
  function render() {
    results.replaceChildren();
    const keys = Array.from(groups.keys());
    if (!keys.length) return;
    const matches = groups.get(keys[selected]);
    const heading = document.createElement('strong');
    heading.textContent = '第 ' + (selected + 1) + ' / ' + keys.length + ' 组 · ' + matches.length + ' 处';
    function choose(i) { selected = i; page = 0; occurrence = 0; render(); }
    results.append(heading, button('上一组', selected > 0, () => choose(selected-1)),
      button('下一组', selected+1 < keys.length, () => choose(selected+1)));
    const preview = document.createElement('img');
    preview.src = matches[occurrence].image; preview.alt = '这组重复页面的本地图片';
    results.append(preview);
    const list = document.createElement('ul');
    const chapters = new Map();
    for (const match of matches) {
      if (!chapters.has(match.name)) chapters.set(match.name, new Set());
      chapters.get(match.name).add(match.chapter);
    }
    matches.slice(page*20, page*20+20).forEach((match, offset) => {
      const li = document.createElement('li');
      const index = page*20 + offset;
      const label = match.name + ' · 第 ' + match.page + ' 页' +
        (chapters.get(match.name).size > 1 ? '（章节 ID ' + match.chapter + '）' : '');
      const select = button(label, true, () => {
        occurrence = index;
        preview.src = match.image;
        for (const choice of list.querySelectorAll('button')) choice.setAttribute('aria-pressed', String(choice === select));
      });
      select.setAttribute('aria-pressed', String(index === occurrence));
      li.append(select);
      list.append(li);
    });
    results.append(list);
    if (matches.length > 20) results.append(button('上一批位置', page > 0, () => { page--; render(); }),
      button('下一批位置', (page+1)*20 < matches.length, () => { page++; render(); }));
  }
  function fail(message) {
    stop(); groups.clear(); results.replaceChildren(); status.textContent = message; restart.hidden = false;
  }
  function start() {
    stop(); groups.clear(); selected = 0; page = 0; occurrence = 0; results.replaceChildren(); restart.hidden = true;
    status.textContent = '正在读取本地下载目录…';
    const params = new URLSearchParams(location.search);
    const path = '/api/manga/' + encodeURIComponent(params.get('source')) + '/' +
      encodeURIComponent(params.get('id')) + '/duplicate-pages';
    const active = new EventSource(path);
    stream = active;
    active.onerror = () => { if (stream === active) fail('核对中断，可以重新核对。'); };
    active.onmessage = ({data}) => {
      if (stream !== active) return;
      try {
        const row = JSON.parse(data);
        if (row.event === 'inventory') status.textContent = '已找到 ' + row.pages + ' 页';
        if (row.event === 'compare') status.textContent = '正在比对文件 ' + row.checked + ' / ' + row.total;
        if (row.event === 'match') {
          if (!groups.has(row.digest)) groups.set(row.digest, []);
          groups.get(row.digest).push(...row.locations);
        }
        if (row.event === 'error') fail(row.message);
        if (row.event === 'done') {
          stop();
          status.textContent = '共 ' + row.pages + ' 页，发现 ' + row.groups + ' 组内容相同的图片。' +
            (row.skipped ? '有 ' + row.skipped + ' 项变化或无法读取，可重新核对。' : '');
          render(); restart.hidden = false;
        }
      } catch { fail('结果读取失败，请重新核对。'); }
    };
  }
  document.getElementById('check-duplicate-pages').onclick = () => {
    document.getElementById('detail-more').close();
    dialog.showModal(); start();
  };
  restart.onclick = start;
  dialog.querySelector('.duplicate-close').onclick = () => dialog.close();
  dialog.addEventListener('close', stop);
  window.addEventListener('pagehide', stop);
})();
