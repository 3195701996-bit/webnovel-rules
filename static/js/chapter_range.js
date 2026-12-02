(() => {
  'use strict';
  const id = name => document.getElementById(name);
  const form = id('range-form');
  let draft = null;

  async function post(path, body) {
    const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || '请求失败，请重试。');
    return data;
  }
  function status(text, failed = false) {
    id('message').textContent = text;
    id('message').toggleAttribute('data-error', failed);
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(form));
    form.querySelector('fieldset').disabled = true;
    status('正在按章节顺序读取…');
    try {
      draft = await post('/api/chapter-ranges/preview', body);
      const chapters = draft.book.chapters;
      id('range-heading').textContent = '已读取 ' + chapters.length + ' 章';
      id('chapters').replaceChildren(...chapters.map(row => {
        const item = document.createElement('li');
        const details = document.createElement('details');
        const summary = document.createElement('summary');
        summary.textContent = row.title + ' · ' + row.pages.length + ' 页';
        const excerpt = document.createElement('p');
        excerpt.textContent = row.text.length > 400 ? row.text.slice(0, 400) + '…' : row.text;
        details.append(summary, excerpt);
        item.append(details);
        return item;
      }));
      id('save').hidden = !draft.complete;
      form.hidden = true;
      id('preview').hidden = false;
      status(draft.complete ? '已抵达末章。' : draft.reason, !draft.complete);
      id('range-heading').focus();
    } catch (error) { status(error.message, true); }
    finally { form.querySelector('fieldset').disabled = false; }
  });
  id('edit').addEventListener('click', () => {
    draft = null;
    id('preview').hidden = true;
    form.hidden = false;
    status('');
    form.elements.start_url.focus();
  });
  id('save').addEventListener('click', async () => {
    if (!draft?.complete) return;
    id('save').disabled = id('edit').disabled = true;
    try {
      const data = await post('/api/chapter-ranges', {book: draft.book, revision: draft.revision});
      id('read').href = data.reader_url;
      id('detail').href = data.detail_url;
      id('result').hidden = false;
      id('preview').hidden = true;
      status(data.created ? '已存入本地书库。' : '本地书库已有这一版本。');
      id('read').focus();
      draft = null;
    } catch (error) { status(error.message, true); }
    finally { id('save').disabled = id('edit').disabled = false; }
  });
})();
