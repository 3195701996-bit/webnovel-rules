(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const book = new URLSearchParams(location.search).get('book') || '';
  let page = 1, turn = 0;
  function element(tag, text = '') {
    const node = document.createElement(tag); node.textContent = text; return node;
  }
  function button(text, fn) {
    const node = element('button', text);
    node.type = 'button'; node.className = 'btn'; node.onclick = fn; return node;
  }
  async function request(url, body) {
    const res = await fetch(url, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {cache:'no-store'});
    const data = await res.json();
    if (!res.ok || !data.ok) throw Object.assign(Error(data.error || '无法读取生词，请重试。'), {status:res.status});
    return data;
  }
  function excerpt(item) {
    const chars = Array.from(item.sentence), offset = item.word_offset;
    const row = element('p');
    row.append(chars.slice(0, offset).join(''), element('mark', item.word), chars.slice(offset + [...item.word].length).join(''));
    return row;
  }
  function card(item) {
    const section = element('section'), info = element('p'), actions = element('div'), feedback = element('div');
    actions.className = 'actions'; feedback.setAttribute('role', 'status');
    info.textContent = item.book_title + ' · ' + item.anchor.title;
    const due = new Date(item.due_at * 1000).toLocaleString();
    section.append(element('h2', item.word), info, excerpt(item), element('p', '复习时间 ' + due), actions, feedback);
    const path = '/api/vocabulary/' + encodeURIComponent(item.id);
    actions.append(button('回看原句', async () => {
      try {
        const data = await request(path + '/original');
        feedback.replaceChildren(data.anchor.title + ' · 第 ' + (data.anchor.paragraph + 1) + ' 段', excerpt(data));
      } catch (e) { feedback.textContent = e.message; }
    }));
    for (const [label, result] of [['忘了','forgot'],['记得','remembered']]) {
      actions.append(button(label, async () => {
        const controls = [...actions.querySelectorAll('button')];
        controls.forEach(b => { b.disabled = true; });
        try {
          const reply = await request(path + '/review', {result, version:item.version});
          await load('下次复习 ' + new Date(reply.card.due_at * 1000).toLocaleString() + '。');
        } catch (e) {
          if (e.status === 409) await load(e.message + '。');
          else { feedback.textContent = e.message; controls.forEach(b => { b.disabled = false; }); }
        }
      }));
    }
    actions.append(button('移出生词本', async () => {
      if (!confirm('移除“' + item.word + '”的这条原句和复习记录？')) return;
      try {
        await request(path + '/remove', {version:item.version});
        await load('已移除。');
      } catch (e) { if (e.status === 409) await load(e.message); else feedback.textContent = e.message; }
    }));
    return section;
  }
  async function load(message = '') {
    const current = ++turn;
    $('prev').disabled = $('next').disabled = true;
    try {
      const q = new URLSearchParams({book, page, due:$('view').value});
      const data = await request('/api/vocabulary?' + q);
      if (turn !== current) return;
      if (!data.items.length && page > 1) { page--; return load(message); }
      $('cards').replaceChildren(...data.items.map(card));
      $('status').textContent = message + (data.total ? '待复习 ' + data.due + ' 条，共 ' + data.total + ' 条。'
        : '选中正文里的词，打开查词后即可收藏原句。');
      $('page').textContent = '第 ' + page + ' 页';
      $('prev').disabled = page === 1; $('next').disabled = !data.has_more;
    } catch (e) { if (turn === current) $('status').textContent = e.message; }
  }
  $('view').onchange = () => { page = 1; load(); };
  $('prev').onclick = () => { page--; load(); };
  $('next').onclick = () => { page++; load(); };
  $('all-books').hidden = !book;
  load();
})();
