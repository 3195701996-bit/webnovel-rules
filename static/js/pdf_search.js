(() => {
  const el = id => document.getElementById(id);
  const dialog = el('pdf-search'), input = el('pdf-query');
  const {key, pages} = document.body.dataset;
  const image = el('hit-sheet').querySelector('img');
  let query = '', cursor, hits = [], missing = [], active = -1, request;

  function results() {
    active = -1;
    el('search-list').hidden = false;
    el('search-preview').hidden = true;
  }
  function reset() {
    request?.abort(); request = null;
    query = ''; cursor = null; hits = []; missing = [];
    el('search-hits').replaceChildren();
    el('search-status').textContent = ''; el('missing-pages').textContent = '';
    el('search-more').hidden = true;
    results();
  }
  function close() {
    if (history.state?.pdfSearch === key) history.back();
    else dialog.close();
  }
  el('open-search').onclick = () => {
    reset(); input.value = '';
    history.pushState({pdfSearch:key}, '');
    dialog.showModal(); input.focus();
  };
  el('leave-search').onclick = close;
  function followHistory() {
    if (history.state?.pdfSearch === key) {
      if (!dialog.open) { reset(); input.value = ''; dialog.showModal(); }
    } else if (dialog.open) dialog.close();
  }
  addEventListener('popstate', followHistory);
  followHistory();
  dialog.onclose = reset;
  dialog.oncancel = e => { e.preventDefault(); if (active >= 0) results(); else close(); };
  input.oninput = reset;

  function fit() {
    if (active < 0 || !image.naturalWidth) return;
    const view = el('hit-view'), sheet = el('hit-sheet');
    const scale = Math.min(view.clientWidth/image.naturalWidth, view.clientHeight/image.naturalHeight);
    sheet.style.width = image.naturalWidth*scale + 'px';
    sheet.style.height = image.naturalHeight*scale + 'px';
  }
  new ResizeObserver(fit).observe(el('hit-view'));
  function show(index) {
    active = index;
    const hit = hits[index];
    el('search-list').hidden = true;
    el('search-preview').hidden = false;
    el('which-hit').textContent = '第 ' + hit.page + ' 页 · 第 ' + (index+1) + ' 处';
    el('hit-text').textContent = hit.text; el('copy-status').textContent = '';
    el('earlier').disabled = index === 0;
    el('later').disabled = index === hits.length-1;
    const sheet = el('hit-sheet');
    sheet.style.visibility = 'hidden';
    image.onload = () => { fit(); sheet.style.visibility = 'visible'; };
    image.onerror = () => { el('which-hit').textContent = '第 ' + hit.page + ' 页无法显示'; };
    image.src = '/api/pdf/' + key + '/page/' + hit.page + '.png';
    el('hit-boxes').replaceChildren(...hit.rects.map(([l,t,r,b]) => {
      const box = document.createElement('span');
      Object.assign(box.style, {left:l*100+'%',top:t*100+'%',width:(r-l)*100+'%',height:(b-t)*100+'%'});
      return box;
    }));
  }
  el('earlier').onclick = () => show(active-1);
  el('later').onclick = () => show(active+1);
  el('back-hits').onclick = () => { const i = active; results(); el('search-hits').children[i]?.firstChild.focus(); };
  el('copy-hit').onclick = async () => {
    const text = hits[active].text;
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const field = document.createElement('textarea');
        field.value = text; dialog.append(field); field.select();
        try { if (!document.execCommand('copy')) throw Error(); } finally { field.remove(); }
      }
      el('copy-status').textContent = '已复制';
    } catch { el('copy-status').textContent = '请选中命中文字后复制'; }
  };
  async function load() {
    if (!cursor || request) return;
    const controller = new AbortController();
    request = controller;
    el('search-more').hidden = true;
    try {
      const initial = hits.length;
      do {
        el('search-status').textContent = '正在检索第 ' + cursor[0] + ' 页…';
        const response = await fetch('/api/pdf/' + key + '/text-search', {
          method:'POST', headers:{'Content-Type':'application/json'}, cache:'no-store',
          signal:controller.signal, body:JSON.stringify({q:query,page:cursor[0],offset:cursor[1]})
        });
        const data = await response.json();
        if (controller.signal.aborted) return;
        if (!response.ok) throw Error(data.error || '检索失败');
        for (const hit of data.hits) {
          const index = hits.length;
          hits.push(hit);
          const li = document.createElement('li'), button = document.createElement('button');
          button.textContent = '第 ' + hit.page + ' 页 · ' + hit.excerpt;
          button.onclick = () => show(index); li.append(button); el('search-hits').append(li);
        }
        missing.push(...data.unavailable); cursor = data.next;
        el('missing-pages').textContent = missing.length ? '此页不可检索（无可用文字层）：第 ' + missing.join('、') + ' 页' : '';
      } while (cursor && hits.length === initial);
      const count = Number(pages) - missing.length;
      el('search-status').textContent = cursor ? '已找到 ' + hits.length + ' 处，还有原页待检索'
        : count ? '已检索 ' + count + ' 个有文字的原页，找到 ' + hits.length + ' 处' : '文档没有可检索的文字层';
    } catch (e) {
      if (!controller.signal.aborted) el('search-status').textContent = e.message || '检索失败';
    } finally {
      if (request === controller) { request = null; el('search-more').hidden = !cursor; }
    }
  }
  dialog.querySelector('form').onsubmit = e => {
    e.preventDefault(); reset(); query = input.value.trim();
    if (!query || [...query].length > 200) {
      el('search-status').textContent = '请输入 1 至 200 字的搜索内容';
      return;
    }
    input.blur(); cursor = [1,0]; load();
  };
  el('search-more').onclick = load;
})();
