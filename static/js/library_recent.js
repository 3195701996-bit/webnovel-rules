(() => {
  const list = document.getElementById('recent-list');
  if (!list) return;
  const status = document.getElementById('recent-status');
  const query = document.getElementById('recent-query');
  const kind = document.getElementById('recent-kind');
  const more = document.getElementById('recent-more');
  const refresh = document.getElementById('recent-refresh');
  const params = new URLSearchParams(location.search);
  query.value = params.get('q') || '';
  const labels = {novel:'小说', manga:'漫画', audiobook:'有声书'};
  kind.value = Object.hasOwn(labels, params.get('kind')) ? params.get('kind') : '';
  let works = [], limit = 50, warnings = [];

  function link(title, href) {
    const a = document.createElement('a');
    a.textContent = title;
    a.href = href;
    return a;
  }
  function render() {
    const term = query.value.trim().toLocaleLowerCase();
    const matches = works.filter(work => (!kind.value || work.kind === kind.value) &&
      work.title.toLocaleLowerCase().includes(term));
    const rows = document.createDocumentFragment();
    for (const work of matches.slice(0, limit)) {
      const row = document.createElement('article');
      row.className = 'recent-work';
      const meta = document.createElement('p');
      meta.textContent = [labels[work.kind], work.position].filter(Boolean).join(' · ');
      const info = document.createElement('div');
      info.append(link(work.title, work.detail), meta);
      row.append(info, link(work.kind === 'audiobook' ? '继续收听' : '继续阅读', work.reader));
      rows.append(row);
    }
    list.replaceChildren(rows);
    more.hidden = matches.length <= limit;
    const count = matches.length ? '共 ' + matches.length + ' 部' :
      term || kind.value ? '没有匹配记录' : '暂无阅读记录';
    status.textContent = [warnings.length && !matches.length ? '' : count, ...warnings].filter(Boolean).join('。');
  }
  async function load() {
    if (refresh.disabled) return;
    refresh.disabled = true;
    status.textContent = '正在读取最近阅读…';
    const results = await Promise.allSettled([
      requestJSON('/api/books').then(data => data.books.filter(b => b.last_read_ts > 0).map(b => ({
        kind:'novel', title:b.name || b.key, ts:b.last_read_ts, position:b.read_note || b.read_name,
        detail:'/novel_detail?' + new URLSearchParams({key:b.key, catalog:'full'}),
        reader:'/reader/' + encodeURIComponent(b.key)
      }))),
      requestJSON('/api/manga/history?view=timeline').then(data => {
        if (data.recoverable || !Array.isArray(data.history)) throw Error(data.error || '历史不可读');
        return data.history.map(c => ({
          kind:'manga', title:c.title || c.comic_id, ts:c.ts, position:c.pos,
          detail:'/manga_detail?' + new URLSearchParams({source:c.source, id:c.comic_id, from:'recent'}),
          reader:'/manga_reader?' + new URLSearchParams({source:c.source, cid:c.comic_id})
        }));
      }),
      requestJSON('/api/audiobooks').then(data => data.books.filter(b => b.last_played > 0).map(b => ({
        kind:'audiobook', title:b.title, ts:b.last_played,
        position:window.audioBookTime(b.position_ms) + ' · ' + b.format.toUpperCase() + ' · 版本 ' + b.id.slice(0,10),
        detail:'/audiobooks/' + encodeURIComponent(b.id), reader:'/audiobooks/' + encodeURIComponent(b.id)
      })))
    ]);
    warnings = [];
    for (const [i, result] of results.entries()) {
      const type = ['novel','manga','audiobook'][i];
      if (result.status === 'fulfilled') works = works.filter(w => w.kind !== type).concat(result.value);
      else warnings.push(labels[type] + '记录暂时无法刷新，请重试');
    }
    works.sort((a, b) => b.ts - a.ts);
    render();
    refresh.disabled = false;
  }
  function filter() {
    const url = new URL(location.href);
    url.searchParams.set('tab', 'recent');
    for (const [key, value] of [['q', query.value], ['kind', kind.value]]) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    history.replaceState(history.state, '', url);
    limit = 50;
    render();
  }
  query.addEventListener('input', filter);
  kind.addEventListener('change', filter);
  refresh.addEventListener('click', load);
  more.addEventListener('click', () => { limit += 50; render(); });
  window.addEventListener('pageshow', event => { if (event.persisted) load(); });
  load();
})();
