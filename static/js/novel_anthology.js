(() => {
  const find = id => document.getElementById(id);
  const selected = [];
  const books = new Map();
  const nameCounts = new Map();
  let busy = false;
  function identity(book) {
    const suffix = nameCounts.get(book.name) > 1 ? '版本 ' + book.key.slice(-8) : '';
    return [book.author, suffix].filter(Boolean).join(' · ');
  }
  function update() {
    find('save').disabled = busy || selected.length < 2 || !find('name').value.trim();
    find('name').disabled = busy;
    for (const box of find('books').querySelectorAll('input')) box.disabled = busy;
    find('order').replaceChildren();
    selected.forEach((key, index) => {
      const row = document.createElement('li');
      const label = document.createElement('span');
      const name = books.get(key).name;
      label.textContent = (index + 1) + '. ' + name;
      if (nameCounts.get(name) > 1) {
        label.append(' · ' + identity(books.get(key)));
      }
      row.append(label);
      for (const [delta, caption] of [[-1, '上移'], [1, '下移']]) {
        const button = document.createElement('button');
        button.className = 'btn small';
        button.textContent = caption;
        button.setAttribute('aria-label', caption + name + (nameCounts.get(name) > 1 ? ' ' + identity(books.get(key)) : ''));
        button.disabled = busy || !selected[index + delta];
        button.onclick = () => {
          selected.splice(index, 1);
          selected.splice(index + delta, 0, key);
          update();
          const at = find('order').children[index + delta];
          (at.querySelector('button:not(:disabled)') || find('save')).focus();
        };
        row.append(button);
      }
      find('order').append(row);
    });
  }
  async function load() {
    try {
      const response = await fetch('/api/books');
      if (!response.ok) throw new Error('无法读取本地书架');
      for (const book of (await response.json()).books.filter(b => b.done > 0)) {
        books.set(book.key, book);
        nameCounts.set(book.name, (nameCounts.get(book.name) || 0) + 1);
      }
      for (const book of books.values()) {
        const label = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        const text = document.createElement('span');
        text.textContent = book.name;
        const meta = document.createElement('small');
        meta.textContent = [identity(book), book.done + '/' + book.total + ' 章'].filter(Boolean).join(' · ');
        text.append(meta);
        label.append(box, text);
        find('books').append(label);
        box.onchange = () => {
          if (box.checked) selected.push(book.key);
          else selected.splice(selected.indexOf(book.key), 1);
          update();
        };
      }
      if (books.size < 2) find('notice').textContent = '书架至少需要两本已有本地章节的小说。';
    } catch (err) { find('notice').textContent = err.message; }
  }
  find('name').oninput = update;
  find('save').onclick = async () => {
    const title = find('name').value.trim();
    const params = new URLSearchParams({title});
    for (const key of selected) params.append('book', key);
    busy = true;
    update();
    find('notice').textContent = '正在生成合订本…';
    try {
      const response = await fetch('/api/novel-anthology.epub?' + params);
      if (!response.ok) throw new Error((await response.json()).error || '生成失败');
      const url = URL.createObjectURL(await response.blob());
      const save = document.createElement('a');
      save.href = url;
      save.download = title.replace(/[/\\:*?"<>|]/g, '_') + '.epub';
      save.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      find('notice').textContent = '已生成合订本。';
    } catch (err) { find('notice').textContent = err.message; }
    finally { busy = false; update(); }
  };
  load();
})();
