function showIssueCoverage({anchor, panel, notice, begin, editionRows, button, back}) {
  const api = '/api/edition-links/issues';
  let report, selected, copy;
  const ref = row => ({kind:'manga', source:row.source, key:row.key, title:row.title, local:!!row.local});
  const query = row => new URLSearchParams({...ref(row), local:row.local ? '1' : '0'});
  const node = (tag, text) => Object.assign(document.createElement(tag), {textContent:text});
  const field = (label, control) => {
    const el = node('label', label); el.append(control); return el;
  };
  const input = (value, type = 'text') => Object.assign(document.createElement('input'), {value, type});
  const select = () => document.createElement('select');
  function frame(title, message = '') {
    const signal = begin(message);
    panel.replaceChildren(button('返回作品版本', back), node('h3', title));
    return signal;
  }
  function error(err, signal) {
    if (signal.aborted) return;
    notice.textContent = err.message;
    panel.append(button('重新读取收录资料', load));
  }
  async function load() {
    const signal = frame('收录期号', '正在读取馆藏…');
    try {
      report = await requestJSON(api + '?' + query(anchor), {signal});
      if (!signal.aborted) draw();
    } catch (err) { error(err, signal); }
  }
  async function save(row, changes) {
    const signal = begin('正在保存…');
    panel.inert = true;
    try {
      const saved = await requestJSON(api, {method:'POST', body:{
        work:ref(row), revision:report.revision, ...changes
      }});
      if (signal.aborted) return;
      // A write may target a sibling. Keep the originating edition selected.
      report = saved;
      draw('已保存');
    } catch (err) { if (!signal.aborted) { panel.inert = false; error(err, signal); } }
  }
  async function open(row) {
    const signal = begin('正在核对本地原页…');
    const params = query(row);
    params.set('issue', selected); params.set('revision', report.revision);
    try {
      const loc = await requestJSON(api + '/open?' + params, {signal});
      if (signal.aborted) return;
      location.assign('/manga_reader?' + new URLSearchParams({
        source:loc.source, cid:loc.key, title:loc.title, ch:loc.index,
        chapter_id:loc.chapter_id, pg:loc.page, catalog:'local'
      }));
    } catch (err) { error(err, signal); }
  }
  function numbers(list) {
    const out = [];
    for (let i = 0; i < list.length;) {
      const start = i++;
      while (i < list.length && list[i] === list[i-1]+1) i++;
      if (i-start >= 3) out.push(list[start] + '–' + list[i-1]);
      else out.push(...list.slice(start,i));
    }
    return out.join('、');
  }
  function catalog() {
    frame('已知系列期号');
    const value = input(numbers(report.known));
    value.placeholder = '如 1–6 或 1、3、5–8';
    panel.append(field('系列期号', value), button('保存系列期号', () => save(anchor, {action:'catalog', numbers:value.value})),
      button('取消', () => draw()));
    value.focus();
  }
  async function edit(row) {
    const signal = frame('编辑第 ' + selected + ' 期收录');
    const old = row.mappings.find(m => m.issue === selected);
    const evidence = select(), chapter = select(), page = input(old?.page || 1, 'number');
    for (const [id, label] of [['pending','待核对'],['reader','读者已核对'],['publisher','出版社目录']])
      evidence.add(new Option(label,id));
    evidence.value = old?.evidence || 'pending';
    const citation = input(old?.citation || ''); citation.maxLength = 500;
    const cite = field('目录出处', citation);
    evidence.onchange = () => { cite.hidden = evidence.value !== 'publisher'; };
    evidence.onchange();
    chapter.add(new Option('仅登记馆藏', ''));
    if (old?.chapter_id) chapter.add(new Option(old.chapter_id, old.chapter_id));
    chapter.value = old?.chapter_id || '';
    page.min = '1'; page.step = '1';
    const leaf = field('起始原页', page);
    chapter.onchange = () => { leaf.hidden = !chapter.value; };
    chapter.onchange();
    panel.append(node('p', row.label || row.title));
    if (!row.owned) panel.append(node('p','此副本未标持有，可在作品版本中设置。'));
    panel.append(field('收录依据', evidence), cite,
      field('本地章节', chapter), leaf);
    const commit = button('保存收录', () => save(row, {action:'map', issue:selected, evidence:evidence.value,
      citation:citation.value, chapter_id:chapter.value, page:chapter.value ? page.valueAsNumber : null}));
    panel.append(commit);
    if (old) panel.append(button('移除此期收录', () => save(row, {action:'remove', issue:selected})));
    panel.append(button('取消', () => draw()));
    const path = '/api/manga/' + encodeURIComponent(row.source) + '/' + encodeURIComponent(row.key) + '?catalog=local';
    try {
      const data = await requestJSON(path, {signal});
      if (signal.aborted) return;
      const opts = [...(data.volumes || []), ...(data.chapters || [])];
      for (const ch of opts) {
        const found = [...chapter.options].find(o => o.value === ch.id);
        if (found) found.text = ch.name || ch.id;
        else chapter.add(new Option(ch.name || ch.id, ch.id));
      }
    } catch (err) { if (!signal.aborted) notice.textContent = '本地目录不可用，可仅登记馆藏。'; }
  }
  function draw(message = '') {
    frame('收录期号', message);
    const known = report.known;
    panel.append(node('p', '已知系列期号：' + (numbers(known) || '待登记')), button('编辑系列期号', catalog));
    if (!known.length) return;
    panel.append(node('p', '缺期：' + (numbers(report.missing) || '无')),
      node('p', '待核对：' + (numbers(report.review) || '无')));
    if (!known.includes(selected)) selected = known[0];
    const issues = select();
    for (const n of known) issues.add(new Option('第 ' + n + ' 期', n));
    issues.value = selected;
    issues.onchange = () => { selected = Number(issues.value); draw(); panel.querySelector('select').focus(); };
    panel.append(field('查看期号', issues));
    const rows = editionRows(report.editions.map(r => ({...r, kind:'manga'})));
    const unknown = rows.filter(({row}) => row.owned && !row.mappings.length);
    if (unknown.length) panel.append(node('p','收录范围待核对：' + unknown.map(e => e.heading).join('、')));
    let found = false;
    for (const {row, heading, detail} of rows) {
      const m = row.mappings.find(m => m.issue === selected);
      if (!row.owned || !m) continue;
      found = true;
      const article = node('article', '');
      article.append(node('h4', heading), node('p', detail),
        node('p', m.evidence === 'pending' ? '待核对' : m.evidence === 'reader' ? '读者已核对' : '出版社目录 · ' + m.citation));
      if (m.evidence !== 'pending' && m.chapter_id) article.append(button('打开原第 ' + m.page + ' 页', () => open(row)));
      else if (!m.chapter_id) article.append(node('p', '尚无本地起始页'));
      panel.append(article);
    }
    if (!found) panel.append(node('p','没有登记收录此期的已持有副本。'));
    const editions = select();
    rows.forEach(({row, heading, detail}, i) => editions.add(new Option(heading + ' · ' + detail + (row.owned ? '' : ' · 未标持有'), i)));
    const idx = rows.findIndex(({row}) => row.source === (copy || anchor).source && row.key === (copy || anchor).key);
    editions.selectedIndex = Math.max(0,idx);
    panel.append(field('登记副本', editions), button('编辑此期收录', () => {
      copy = rows[editions.selectedIndex].row; edit(copy);
    }));
  }
  load();
}
