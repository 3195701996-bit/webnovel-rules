(() => {
  const root = '/api/library/file-health';
  const byId = id => document.getElementById(id);
  const status = text => { byId('health-status').textContent = text; };
  const names = {archive:'原包损坏或缺失', missing_page:'缺页', damaged_page:'页图损坏', cover_write:'封面缓存写入失败'};
  const info = {
    archive:'请选择原 CBZ；由 CBR 导入的作品也可选原 CBR。系统会核对阅读副本摘要。',
    missing_page:'请选择对应页的完好图片，保留这部作品的页序。',
    damaged_page:'请选择对应页的完好图片。',
    cover_write:'请检查存储空间或权限，再选择同格式的封面图片。'
  };
  function node(tag, text) {
    const item = document.createElement(tag);
    item.textContent = text;
    return item;
  }
  const api = async (url, options) => {
    const res = await fetch(url, options);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || '读取失败');
    return data;
  };
  const work = b => root + '/' + encodeURIComponent(b.source) + '/' + encodeURIComponent(b.comic_id);
  function label(r) {
    let kind = names[r.kind];
    if (r.kind === 'archive') kind = r.reason === 'missing' ? '原包缺失' : '原包损坏';
    if (r.cover_only) kind = '仅封面缓存写入失败';
    return [kind, r.chapter, r.page ? '第 ' + r.page + ' 页' : ''].filter(Boolean).join(' · ');
  }
  const link = b => {
    const a = node('a', '打开作品');
    a.href = '/manga_detail?' + new URLSearchParams({source:b.source, id:b.comic_id, catalog:'local'});
    return a;
  };
  function action(text, fn) {
    const button = node('button', text);
    button.type = 'button';
    button.className = 'btn small';
    button.onclick = async () => {
      button.disabled = true;
      try { await fn(); } catch (e) { status(e.message); }
      finally { button.disabled = false; }
    };
    return button;
  }
  function pending(rows) {
    const list = byId('pending-files');
    list.replaceChildren();
    for (const r of rows) {
      const li = node('li', '');
      if (r.invalid) {
        li.append(node('strong', '修复记录无法核验'), action('取消替换', async () => {
          await api(root + '/pending/' + encodeURIComponent(r.job), {method:'DELETE'});
          await refreshPending();
        }));
        list.append(li);
        continue;
      }
      li.append(node('strong', r.title), node('p', label(r) + ' · 副本已校验'));
      const url = root + '/pending/' + encodeURIComponent(r.job);
      li.append(node('p', (r.filename || '所选文件') + ' · SHA-256 ' + r.sha256.slice(0, 12)));
      if (r.kind !== 'archive') {
        const image = document.createElement('img');
        image.src = url + '/image'; image.alt = '所选副本预览'; image.loading = 'lazy';
        li.append(image);
      }
      if (r.kind === 'missing_page' || r.kind === 'damaged_page') {
        li.append(node('p', '请核对作品、章节和页码后确认。'));
      }
      li.append(action('确认替换', async () => {
        await api(url + '/apply', {method:'POST'});
        const receipt = node('li', r.title + ' · ' + label(r) + ' · 已修好 ');
        receipt.append(link(r)); byId('repaired-files').prepend(receipt);
        await scan();
      }), action('取消替换', async () => {
        await api(url, {method:'DELETE'}); await refreshPending(); status('已取消替换。');
      }));
      list.append(li);
    }
    byId('pending-section').hidden = !rows.length;
  }
  const refreshPending = async () => pending((await api(root)).pending);
  function issue(book, r) {
    const li = node('li', '');
    li.append(node('strong', book.title), node('p', label(r)), node('p', info[r.kind] + (r.format ? ' 格式 ' + r.format : '')));
    const file = document.createElement('input');
    file.type = 'file'; file.hidden = true;
    file.accept = r.kind === 'archive' ? '.cbz,.cbr,application/vnd.comicbook+zip,application/vnd.comicbook-rar' : 'image/jpeg,image/png,image/webp,image/gif,image/avif';
    const pick = action('选择自己的副本', () => file.click());
    file.onchange = async () => {
      const source = file.files[0];
      if (!source) return;
      pick.disabled = true; status('正在校验所选副本…');
      try {
        await api(work(book) + '/stage?issue=' + encodeURIComponent(r.id) + '&filename=' + encodeURIComponent(source.name), {method:'POST',body:source});
        await refreshPending(); status('副本已校验，可现在确认，也可稍后返回。');
        byId('pending-section').scrollIntoView({block:'nearest'});
      } catch (e) { status(e.message); }
      finally { pick.disabled = false; file.value = ''; }
    };
    li.append(pick, file, link(book));
    byId('file-issues').append(li);
  }
  let generation = 0;
  async function scan() {
    const run = ++generation;
    const button = byId('check-files');
    button.disabled = true;
    const list = byId('file-issues');
    list.replaceChildren();
    let found = 0, unverified = 0;
    try {
      const {books, pending:jobs} = await api(root);
      if (generation !== run) return;
      pending(jobs);
      byId('issues-section').hidden = false;
      for (const [index, book] of books.entries()) {
        status('正在检查 ' + (index + 1) + '/' + books.length + ' · ' + book.title);
        try {
          const data = await api(work(book));
          if (generation !== run) return;
          for (const row of data.issues) { issue(book, row); found++; }
          for (const note of data.notices) { list.append(node('li', book.title + ' · ' + note)); unverified++; }
        } catch (e) { list.append(node('li', book.title + ' · 未能核验 · ' + e.message)); unverified++; }
      }
      status('已检查 ' + books.length + ' 部，发现 ' + found + ' 项问题。' + (unverified ? '另有未核实的内容。' : ''));
    } finally { if (generation === run) button.disabled = false; }
  }
  byId('check-files').onclick = () => scan().catch(e => status(e.message));
  refreshPending().catch(e => status(e.message));
})();
