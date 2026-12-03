(() => {
  const $ = id => document.getElementById(id), selected = new Set();
  let page = 1, generation = 0, exporting = false;
  const path = '/api/vocabulary/anki/';
  async function get(url) {
    const res = await fetch(path + url, {cache:'no-store'});
    const data = await res.json();
    if (!res.ok) throw Error(data.error || '读取失败');
    return data;
  }
  function update() {
    $('count').textContent = '已选 ' + selected.size + ' 条';
    $('save').disabled = exporting || !selected.size;
    $('clear').disabled = !selected.size;
    for (const input of $('choices').querySelectorAll('input')) {
      input.checked = selected.has(input.value);
      input.disabled = !input.checked && selected.size >= 500;
    }
  }
  async function load() {
    const version = ++generation;
    $('choices').replaceChildren();
    $('prev').disabled = $('next').disabled = true;
    $('status').textContent = '';
    try {
      const query = new URLSearchParams({edition:$('edition').value, page});
      const data = await get('choices?' + query);
      if (version !== generation) return;
      for (const card of data.items) {
        const label = document.createElement('label'), input = document.createElement('input');
        input.type = 'checkbox'; input.value = card.id;
        input.onchange = () => { if (input.checked) selected.add(card.id); else selected.delete(card.id); update(); };
        const sentence = document.createElement('small');
        sentence.textContent = card.chapter + ' · ' + card.sentence;
        label.append(input, ' ' + card.word, sentence);
        $('choices').append(label);
      }
      $('page').textContent = '第 ' + page + ' 页';
      $('prev').disabled = page === 1; $('next').disabled = !data.has_more;
      update();
    } catch (e) { if (version === generation) $('status').textContent = e.message; }
  }
  $('edition').onchange = () => { page = 1; load(); };
  $('prev').onclick = () => { page--; load(); }; $('next').onclick = () => { page++; load(); };
  $('clear').onclick = () => { selected.clear(); update(); };
  $('save').onclick = async () => {
    exporting = true; update();
    const ids = [...selected];
    try {
      const response = await fetch(path + 'export', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({ids})});
      if (!response.ok) throw Error((await response.json()).error || '导出失败');
      const url = URL.createObjectURL(await response.blob()), link = document.createElement('a');
      link.href = url; link.download = 'reader-vocabulary.txt'; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      $('status').textContent = '已导出 ' + ids.length + ' 条原句。请在 Anki 中导入文件。';
    } catch (e) { $('status').textContent = e.message; }
    finally { exporting = false; update(); }
  };
  get('editions').then(({items}) => {
    if (!items.length) { $('status').textContent = '请先在生词本收藏原句。'; return; }
    const options = items.map(row => new Option(row.title + ' · ' + row.edition.slice(0, 12) + '（' + row.count + ' 条）', row.edition));
    $('edition').replaceChildren(...options); $('edition').disabled = false;
    const current = items.find(row => row.book_key === document.querySelector('main').dataset.book);
    if (current) $('edition').value = current.edition;
    load();
  }).catch(e => { $('status').textContent = e.message; });
})();
