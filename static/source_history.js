(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const local = document.body.dataset.local === 'yes';
  const base = '/api/books/' + encodeURIComponent(document.body.dataset.key);
  const controls = get('controls'), chapter = get('chapter'), version = get('version'), other = get('other');
  let edition, current, rows = [], notes = [], page = 0, fullText = false, plan, chapters = [];
  function options(select, items, key, label, fallback) {
    select.replaceChildren(...items.map(item => new Option(label(item), item[key])));
    if (items.some(item => item[key] === fallback)) select.value = fallback;
  }
  async function post(path, body) {
    const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok || !result.ok) throw Error(result.error || '操作失败，请重新核对');
    return result;
  }
  const request = (action, data = {}) => post(base + '/source-history', {action, edition, url:chapter.value, ...data});
  function run(fn) {
    return async () => {
      controls.disabled = true;
      get('status').textContent = '';
      try { await fn(); }
      catch (e) { get('status').textContent = e.message; }
      finally { controls.disabled = false; }
    };
  }
  async function compare() {
    get('confirm').hidden = true;
    const selected = rows.find(item => item.rev === version.value);
    get('pin').textContent = selected.pin ? '取消固定选中版' : '固定选中版';
    get('restore').disabled = selected.rev === current;
    const reading = rows.find(r => r.rev === current);
    get('identity').textContent = (reading ? '本机正文为 #' + reading.seq : '本机正文缺失或与已存来源版不同') +
      '。选中版的批注版本标识 ' + selected.reader_rev.slice(0,12);
    get('notes').replaceChildren(...notes.map(note => {
      const p = document.createElement('p');
      p.textContent = '批注出自 ' + note.source_label + ' · ' + note.status + ' · ' + note.quote;
      return p;
    }));
    get('diff').textContent = '';
    get('mode').textContent = fullText ? '返回版本差异' : '阅读选中版全文';
    const diff = await request(fullText ? 'text' : 'diff', {rev:version.value, other:other.value, page});
    get('diff').textContent = (diff.lines.join('\n') || '两版正文相同') + (diff.images_changed ? '\n插图映射有变化' : '');
    get('prev').textContent = fullText ? '上一页正文' : '上一页差异';
    get('next').textContent = fullText ? '下一页正文' : '下一页差异';
    get('prev').disabled = page === 0;
    get('next').disabled = !diff.more;
  }
  async function selectChapter(preserve = false) {
    get('comparison').hidden = true;
    get('empty').textContent = '';
    get('fetch').hidden = local || !chapter.value;
    if (!chapter.value) { get('empty').textContent = '本机没有可对照的章节'; return; }
    const reply = await request('versions');
    current = reply.current;
    rows = reply.versions;
    notes = reply.notes;
    if (!rows.length) { get('empty').textContent = '本章尚无保存的来源修订'; return; }
    const label = r => '#' + r.seq + ' · ' + r.stamp + ' · ' + r.origin + (r.rev === current ? ' · 正在阅读' : '') + (r.pin ? ' · 已固定' : '');
    options(version, rows, 'rev', label, preserve ? version.value : rows.at(-1).rev);
    options(other, rows, 'rev', label, preserve ? other.value : current);
    page = 0;
    await compare();
    get('comparison').hidden = false;
  }
  async function load(preserve = false) {
    const info = await request('list');
    edition = info.edition;
    chapters = info.chapters.filter(c => !local || c.count || c.downloaded);
    const selected = chapter.value || chapters.find(c => c.count)?.url;
    options(chapter, chapters, 'url', c => c.name + '（' + c.count + ' 版）', selected);
    get('keep').value = info.keep;
    get('usage').textContent = '版本库 ' + info.db_bytes + ' 字节，其中压缩正文 ' + info.bytes + ' 字节，已固定 ' + info.pinned + ' 版。';
    get('plan').textContent = '';
    get('retain').hidden = true;
    await selectChapter(preserve);
  }
  chapter.onchange = run(() => selectChapter());
  version.onchange = other.onchange = run(() => { page = 0; return compare(); });
  get('mode').onclick = run(() => { fullText = !fullText; page = 0; return compare(); });
  get('prev').onclick = run(() => { page--; return compare(); });
  get('next').onclick = run(() => { page++; return compare(); });
  get('pin').onclick = run(async () => {
    await request('pin', {rev:version.value, pin:!rows.find(r => r.rev === version.value).pin});
    await load(true);
  });
  get('restore').onclick = () => {
    get('confirm').hidden = false;
    get('confirm').querySelector('span').textContent = '将本机本章替换为 ' + version.selectedOptions[0].textContent + '。';
  };
  get('cancel').onclick = () => { get('confirm').hidden = true; };
  get('apply').onclick = run(async () => {
    await request('restore', {rev:version.value, current});
    await load(true);
    get('status').textContent = '已恢复选中版本。';
  });
  get('fetch').onclick = run(async () => {
    const c = chapters.find(c => c.url === chapter.value);
    await post(base + '/chapter/' + c.index + '?' + new URLSearchParams({chapter_url:c.url, edition}), {});
    await load(); get('status').textContent = '已重新获取本章。';
  });
  get('keep').oninput = () => { get('retain').hidden = true; get('plan').textContent = ''; };
  get('preview').onclick = run(async () => {
    const input = get('keep');
    if (!input.value || !input.reportValidity()) return;
    plan = await request('preview', {keep:Number(input.value)});
    get('plan').textContent = '将移除 ' + plan.count + ' 个旧版，压缩正文 ' + plan.bytes + ' 字节。';
    get('retain').hidden = false;
  });
  get('retain').onclick = run(async () => {
    await request('retain', {keep:plan.keep, token:plan.token});
    await load(); get('status').textContent = '已保存本书保留设置。';
  });
  run(load)();
})();
