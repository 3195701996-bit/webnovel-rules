(() => {
  const dialog = document.getElementById('related-dialog');
  const trigger = document.getElementById('related-button');
  const sourceSection = dialog.querySelector('[data-source]');
  const matches = dialog.querySelector('[data-matches]');
  const status = dialog.querySelector('[data-status]');
  const retry = dialog.querySelector('[data-retry]');
  let current, controller;

  function entry(label, href, reason, cover) {
    const li = document.createElement('li'), link = document.createElement('a');
    link.href = href;
    if (cover && /^https?:\/\//i.test(cover)) {
      const img = document.createElement('img'); img.loading = 'lazy'; img.decoding = 'async'; img.src = cover;
      img.alt = ''; img.referrerPolicy = 'no-referrer'; img.onerror = () => img.remove(); link.append(img);
    }
    const text = document.createElement('span'), title = document.createElement('strong');
    title.textContent = label; text.append(title);
    if (reason) { const why = document.createElement('small'); why.textContent = reason; text.append(why); }
    link.append(text); li.append(link); return li;
  }

  async function load() {
    controller?.abort(); controller = new AbortController();
    const {signal} = controller, work = current;
    const recommendations = work.recommend || [];
    sourceSection.hidden = !recommendations.length;
    sourceSection.querySelector('ul').replaceChildren(...recommendations.map(r =>
      entry(r.title, '/manga_detail?' + new URLSearchParams({source:work.source,id:r.id}), '', r.cover)));
    matches.replaceChildren(); status.textContent = '正在查找书库…'; retry.hidden = true;
    const query = new URLSearchParams({kind:work.kind});
    for (const field of ['source','key','url','author']) if (work[field]) query.set(field,work[field]);
    const tags = Array.isArray(work.tags) ? work.tags : [work.tags];
    for (const tag of tags) if (typeof tag === 'string' && tag.trim()) query.append('tag', tag);
    try {
      const response = await fetch('/api/related?' + query, {signal});
      const data = await response.json();
      if (!response.ok) throw Error(data.error || '读取失败');
      if (signal.aborted) return;
      for (const r of data.entries) {
        const href = r.kind === 'manga' ? '/manga_detail?' + new URLSearchParams({source:r.source,id:r.key,catalog:'local'}) :
          '/novel_detail?' + new URLSearchParams({key:r.key,name:r.title});
        const reason = [r.authors.length ? '同作者 · ' + r.authors.join('、') : '',
          r.tags.length ? '共同题材 · ' + r.tags.join('、') : ''].filter(Boolean).join('　');
        matches.append(entry(r.title, href, reason));
      }
      status.textContent = data.entries.length ? (data.total > data.entries.length ? '显示最相关的 ' + data.entries.length + ' 部，共 ' + data.total + ' 部' : '') :
        (data.has_metadata ? '书库中还没有同作者或相同题材的作品。' : '这部作品暂缺作者和题材信息。');
    } catch (error) {
      if (!signal.aborted) { status.textContent = error.message; retry.hidden = false; }
    }
  }
  trigger.onclick = () => { if (current) { dialog.showModal(); load(); } };
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  dialog.onclose = () => controller?.abort();
  retry.onclick = load;
  window.showRelatedFor = work => {
    controller?.abort(); current = work; trigger.hidden = !work;
    if (dialog.open) dialog.close();
  };
})();
