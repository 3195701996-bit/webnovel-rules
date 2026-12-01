// Local topic preferences and edition-scoped notes. Only the evaluator decides a match.
window.ContentAdvisories = (() => {
  'use strict';
  const api = '/api/content-advisories/';
  const labels = {publisher:'出版资料', community:'读者标注', source:'来源分类', personal:'个人备注'};
  const mixedTags = new Set(['ykmh', 'zaimanhua', 'mxs', 'nhentai']);
  const bindings = new WeakMap();
  const cache = new Map();
  const revisionKey = 'content-advisories-revision';
  let timer, detail, editor;

  function validText(value, maxLength) {
    return typeof value === 'string' && value.length <= maxLength * 2 &&
      value.trim() && [...value].length <= maxLength && !/[\p{Cc}\p{Cs}]/u.test(value);
  }
  const validTopic = value => validText(value, 80);
  function topicsList(values) {
    if (!Array.isArray(values) || values.length > 64 || !values.every(validTopic)) throw Error('题材列表响应无效');
    return values;
  }
  function work(kind, source, id, ...records) {
    if (kind === 'manga' && Number.isSafeInteger(id)) id = String(id);
    if (!validText(source, 512) || !validText(id, 8192)) return null;
    const origin = kind === 'manga' && source === 'mangadex' ? 'community' : 'source';
    let candidates = [];
    for (const record of records) {
      if (!record) continue;
      // An explicit empty array also overrides legacy tags (some adapters mix in author, status or chapter).
      if (Array.isArray(record.content_topics)) { candidates = record.content_topics; break; }
      const fields = [record.genre, record.genres];
      if (kind !== 'manga' || !mixedTags.has(source)) fields.push(record.tags);
      const topics = fields.flatMap(field => typeof field === 'string' ? field.split(/[,，、;；|]/) :
        Array.isArray(field) ? field : []).filter(validTopic);
      if (topics.length) { candidates = topics.map(topic => ({topic, origin})); break; }
    }
    const evidence = [], seen = new Set();
    for (const item of candidates) {
      if (!item || !['publisher', 'source', 'community'].includes(item.origin) || !validTopic(item.topic)) continue;
      const topic = item.topic.trim(), key = JSON.stringify([item.origin, topic]);
      if (seen.has(key)) continue;
      evidence.push({origin:item.origin, topic});
      seen.add(key);
      if (evidence.length === 128) break;
    }
    return {kind, source, id:String(id), evidence};
  }

  // Carry the selected edition's explicit metadata through navigation (including legacy tag-only pages).
  function remember(item) {
    if (!item) return;
    try { sessionStorage.setItem('topic-edition', JSON.stringify(item)); } catch {}
  }
  function remembered(kind, source, id) {
    try {
      const saved = JSON.parse(sessionStorage.getItem('topic-edition'));
      if (saved?.kind === kind && saved.source === source && saved.id === String(id)) {
        return {content_topics:saved.evidence};
      }
    } catch {}
    return null;
  }

  async function evaluate(works) {
    const {enabled, results} = await requestJSON(api + 'evaluate', {method:'POST', body:{works}});
    if (typeof enabled !== 'boolean' || !Array.isArray(results) || results.length !== works.length) {
      throw Error('题材提示响应无效');
    }
    for (const r of results) {
      if (!r || !(enabled ? ['unknown','unmatched','matched'] : ['off']).includes(r.status) ||
          !Array.isArray(r.matches) || (r.status === 'matched') !== Boolean(r.matches.length) ||
          !r.matches.every(m => validTopic(m?.topic) && Array.isArray(m.origins) && m.origins.length &&
            m.origins.every(o => Object.hasOwn(labels, o)))) throw Error('题材提示响应无效');
      topicsList(r.personal);
    }
    return {enabled, results};
  }
  function show(node, binding, result) {
    if (binding.shown === result) return;
    binding.shown = result;
    node.replaceChildren();
    node.hidden = !result || result.status === 'off';
    if (node.hidden) return;
    node.dataset.state = result.status;
    const title = document.createElement('strong');
    const headings = {matched:'题材提示', unknown:'题材资料未知，无法判断', unmatched:'现有标注未匹配偏好', error:'暂时无法读取题材提示'};
    title.textContent = [binding.label, headings[result.status]].filter(Boolean).join(' · ');
    node.append(title);
    for (const match of result.matches || []) {
      const row = document.createElement('span'), origins = document.createElement('small');
      origins.textContent = match.origins.map(o => labels[o]).join('、');
      row.append(match.topic, ' ', origins); node.append(row);
    }
    if (result.status === 'error') {
      const retry = document.createElement('button');
      retry.className = 'btn'; retry.type = 'button'; retry.textContent = '重试题材提示';
      retry.onclick = refresh; node.append(retry);
    }
  }
  async function loadBatch(entries) {
    try {
      const identified = entries.filter(entry => entry.work);
      const {enabled, results} = await evaluate(identified.map(entry => entry.work));
      identified.forEach((entry, i) => { entry.result = results[i]; });
      // A legacy row without an edition identity can report missing data, but cannot look up a personal note.
      for (const entry of entries) {
        if (!entry.work) entry.result = {status:enabled ? 'unknown' : 'off'};
      }
    } catch {
      entries.forEach(entry => { entry.result = {status:'error'}; });
    }
    schedule();
  }
  // Re-renders, streamed cards and pagination share one queue. Disconnected or hidden
  // editions neither join a request nor receive a late response from the old tab.
  function flush() {
    timer = null;
    const pending = [], active = new Set();
    for (const node of document.querySelectorAll('.topic-advisory')) {
      const binding = bindings.get(node);
      if (!binding) continue;
      const tab = node.closest('#manga-search-panel, #manga-browse-panel');
      if (tab?.style.display === 'none') { show(node, binding, null); continue; }
      active.add(binding.key);
      if (!cache.has(binding.key)) {
        const entry = {work:binding.work, result:null};
        cache.set(binding.key, entry); pending.push(entry);
      }
      show(node, binding, cache.get(binding.key).result);
    }
    for (const key of cache.keys()) if (!active.has(key)) cache.delete(key);
    for (let i = 0; i < pending.length; i += 200) loadBatch(pending.slice(i, i + 200));
  }
  function schedule() {
    if (timer == null) timer = setTimeout(flush, 24);
  }
  function refresh() { cache.clear(); schedule(); }
  function changed() {
    refresh();
    try { localStorage.setItem(revisionKey, String(Date.now()) + Math.random()); } catch {}
  }
  window.addEventListener('storage', e => { if (e.key === revisionKey) refresh(); });
  window.addEventListener('pageshow', e => { if (e.persisted) refresh(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

  function mark(parent, item = null, label = '') {
    const node = document.createElement('div');
    node.className = 'topic-advisory'; node.hidden = true;
    bindings.set(node, {work:item, key:JSON.stringify(item), label});
    parent.append(node); schedule();
  }
  function setDetail(item, editionLabel) {
    const section = document.querySelector('.topic-detail');
    if (editor?.item && (!item || item.source !== editor.item.source || item.id !== editor.item.id)) dialog.close();
    detail = item && {item, editionLabel};
    section.hidden = !detail;
    const slot = section.querySelector('.topic-detail-result');
    slot.replaceChildren();
    if (item) mark(slot, item);
    if (dialog.open) showChoices();
  }

  const dialog = document.getElementById('topic-editor');
  const input = document.getElementById('topic-input'), message = document.getElementById('topic-message');
  const save = document.getElementById('topic-save'), reload = document.getElementById('topic-reload');
  const choices = document.getElementById('topic-choices');
  function selectChoices() {
    const lines = new Set(input.value.split('\n').map(line => line.trim()));
    choices.disabled = input.disabled;
    for (const button of choices.querySelectorAll('button')) {
      button.setAttribute('aria-pressed', String(lines.has(button.dataset.topic)));
    }
  }
  function showChoices() {
    const byTopic = new Map();
    for (const {topic, origin} of detail?.item.evidence || []) {
      if (!byTopic.has(topic)) byTopic.set(topic, []);
      byTopic.get(topic).push(labels[origin]);
    }
    const list = choices.querySelector('div');
    list.replaceChildren();
    for (const [topic, origins] of byTopic) {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'btn'; button.dataset.topic = topic;
      button.textContent = topic + ' · ' + origins.join('、');
      button.onclick = () => {
        const lines = input.value.split('\n');
        if (lines.some(line => line.trim() === topic)) input.value = lines.filter(line => line.trim() !== topic).join('\n');
        else input.value += (input.value && !input.value.endsWith('\n') ? '\n' : '') + topic;
        selectChoices();
      };
      list.append(button);
    }
    choices.hidden = !byTopic.size;
    selectChoices();
  }
  input.oninput = selectChoices;
  async function readEditor(session) {
    input.disabled = save.disabled = true;
    reload.hidden = true;
    showChoices();
    message.textContent = '正在读取…';
    try {
      const topics = session.item ? (await evaluate([session.item])).results[0].personal :
        topicsList((await requestJSON(api + 'preferences')).topics);
      if (editor !== session) return;
      session.previous = topics;
      input.value = topics.join('\n');
      input.disabled = save.disabled = false;
      selectChoices();
      message.textContent = ''; input.focus();
    } catch (error) {
      if (editor !== session) return;
      message.textContent = '读取失败：' + error.message;
      reload.hidden = false;
    }
  }
  function openEditor(personal) {
    const item = personal ? detail?.item : null;
    if (personal && !item) return;
    editor = {item};
    document.getElementById('topic-title').textContent = personal ? '此版本的个人备注' : '题材提示偏好';
    document.getElementById('topic-help').textContent = personal ?
      '只为此版本保存题材：' + detail.editionLabel :
      '在这台服务器上设置想提醒的题材。小说和漫画共用这份偏好，清空即可关闭提示。';
    input.value = '';
    readEditor(editor);
    dialog.showModal();
  }
  dialog.onclose = () => { if (!dialog.open) editor = null; };
  document.getElementById('topic-close').onclick = () => dialog.close();
  document.querySelectorAll('.topic-settings').forEach(button => { button.onclick = () => openEditor(false); });
  const personalButton = document.querySelector('.topic-personal');
  if (personalButton) personalButton.onclick = () => openEditor(true);
  reload.onclick = () => readEditor(editor);
  dialog.querySelector('form').onsubmit = async e => {
    e.preventDefault();
    const session = editor;
    if (!session || save.disabled) return;
    const topics = input.value.split('\n').map(t => t.trim()).filter(Boolean);
    if (topics.length > 64 || !topics.every(validTopic)) {
      message.textContent = '请最多填写 64 行，每行 1 至 80 字，且不含控制字符。';
      input.focus(); return;
    }
    input.disabled = save.disabled = true;
    selectChoices();
    message.textContent = '正在保存…';
    const item = session.item;
    const identity = item ? {kind:item.kind, source:item.source, id:item.id} : {};
    try {
      const response = await requestJSON(api + (item ? 'personal' : 'preferences'), {
        method:'PUT', body:{...identity, topics, previous:session.previous}});
      topicsList(response.topics); changed();
      if (editor !== session) return;
      dialog.close(); toast('题材已保存', 'ok');
    } catch (error) {
      if (editor !== session) return;
      input.disabled = false;
      selectChoices();
      if (error.status === 409) {
        refresh();
        const latest = Array.isArray(error.data?.topics) ? error.data.topics.join('、') : '';
        message.textContent = '其他页面已修改。当前保存的题材：' + (latest || '空') + '。草稿已保留，可复制后重新读取。';
        reload.hidden = false;
      } else {
        save.disabled = false;
        message.textContent = '保存失败：' + error.message;
      }
    }
  };
  return {work, remember, remembered, mark, setDetail, schedule};
})();
