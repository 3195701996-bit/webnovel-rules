'use strict';

async function mountRssIssue(view, root) {
  const panel = view.panel;
  const form = panel.querySelector('form');
  const fields = form.elements;
  const feedsList = panel.querySelector('.issue-feeds');
  const status = panel.querySelector('.issue-status');
  const result = panel.querySelector('.issue-result');
  const preview = form.querySelector('[type=submit]');
  const download = panel.querySelector('.issue-download');
  const reload = panel.querySelector('.issue-reload');
  const selected = new Set();
  let reviewed;
  let pending;
  let frame;

  function beginRequest() {
    pending = new AbortController();
    return pending.signal;
  }

  function cancel() {
    pending?.abort();
    pending = null;
    frame?.remove();
    frame = null;
  }
  view.dispose = cancel;

  function invalidate(notice = '') {
    cancel();
    reviewed = null;
    result.hidden = true;
    download.disabled = true;
    preview.disabled = !feedsList.querySelector('input');
    reload.hidden = true;
    reload.disabled = false;
    status.textContent = notice;
  }

  function numberSources() {
    const numbers = new Map(Array.from(selected, (id, i) => [id, i + 1]));
    for (const input of feedsList.querySelectorAll('input')) {
      const number = numbers.get(input.value);
      input.closest('label').querySelector('.position').textContent = number ? '第 ' + number + ' 个' : '';
    }
  }

  async function loadSources(signal) {
    const {feeds} = await requestJSON(root, {signal});
    if (signal.aborted) return;
    const ids = new Set(feeds.map(feed => feed.id));
    for (const id of selected) if (!ids.has(id)) selected.delete(id);
    feedsList.replaceChildren(...feeds.map(feed => {
      const item = document.createElement('li');
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.name = 'feed';
      box.value = feed.id;
      box.checked = selected.has(feed.id);
      const name = document.createElement('span');
      name.textContent = feed.title || feed.url;
      if (feed.title) {
        const url = document.createElement('small');
        url.textContent = feed.url;
        name.append(url);
      }
      const position = document.createElement('small');
      position.className = 'position';
      label.append(box, name, position);
      item.append(label);
      return item;
    }));
    numberSources();
    preview.disabled = !feeds.length;
    if (!feeds.length) status.textContent = '还没有订阅源，请返回“我的订阅”添加。';
  }

  fields.title.value = '阅读周刊 ' + new Date().toISOString().slice(0, 10);
  await loadSources(beginRequest());

  form.oninput = event => {
    const changed = event.target;
    const needsPreview = reviewed || !result.hidden || preview.disabled;
    invalidate(needsPreview ? '选项已更改，请重新预览。' : '');
    for (const input of [fields.title, fields.until, feedsList.querySelector('input')]) {
      input?.setCustomValidity('');
    }
    if (changed.name !== 'feed') return;
    if (changed.checked && selected.size >= 32) {
      changed.checked = false;
      status.textContent = '最多可选 32 个订阅源。';
    } else if (changed.checked) {
      selected.add(changed.value);
    } else {
      selected.delete(changed.value);
    }
    numberSources();
  };

  function rules() {
    const query = new URLSearchParams();
    for (const id of selected) query.append('feed', id);
    query.set('title', fields.title.value.trim());
    query.set('unread', fields.unread.checked ? '1' : '0');
    query.set('order', fields.order.value);
    query.set('per_feed', fields.per_feed.valueAsNumber);
    if (fields.since.value) query.set('since', fields.since.value);
    if (fields.until.value) query.set('until', fields.until.value);
    return query;
  }

  function failed(action, code, detail) {
    const reason = {
      404: '所选订阅已移除，请重新读取订阅列表。',
      409: '本期内容已变化，请重新预览。',
    }[code] || (detail ? detail + '。' : '') + '请调整条件或重新预览后再试。';
    invalidate(action + '失败' + (code ? '（HTTP ' + code + '）' : '') + '。' + reason);
    // Older browsers may display the JSON error without exposing its HTTP status.
    reload.hidden = code !== 404 && !!code;
  }

  reload.onclick = async () => {
    invalidate('正在读取订阅列表…');
    reload.hidden = false;
    reload.disabled = true;
    const signal = beginRequest();
    try {
      await loadSources(signal);
      if (signal.aborted) return;
      reload.hidden = true;
      if (!preview.disabled) status.textContent = '订阅列表已更新，请确认所选订阅源并重新预览。';
    } catch (error) {
      if (signal.aborted) return;
      status.textContent = '读取订阅列表失败。' + error.message;
      reload.disabled = false;
    }
  };

  function renderPreview(data, query) {
    const title = query.get('title');
    const ids = query.getAll('feed');
    const limit = Number(query.get('per_feed'));
    if (data.title !== title || typeof data.revision !== 'string' || !data.revision ||
        !Array.isArray(data.sources) || data.sources.length !== ids.length ||
        !data.sources.every((s, i) => s.id === ids[i] && typeof s.title === 'string' &&
          Number.isInteger(s.count) && s.count >= 0 && s.count <= limit) ||
        data.sources.reduce((n, s) => n + s.count, 0) !== data.total) {
      throw new Error('服务器返回的预览与所选条件不符');
    }
    result.querySelector('h2').textContent = title;
    result.querySelector('p').textContent = '共收录 ' + data.total + ' 篇';
    const names = new Map(data.sources.map(source => [source.id, source.title]));
    const sample = result.querySelector('.issue-sample');
    const items = Array.isArray(data.sample) ? data.sample.slice(0, 5) : [];
    sample.querySelector('ol').replaceChildren(...items.filter(item =>
      item && names.has(item.feed) && typeof item.title === 'string'
    ).map(item => {
      const li = document.createElement('li');
      li.textContent = item.title || '无标题文章';
      const source = document.createElement('small');
      source.textContent = names.get(item.feed);
      li.append(' · ', source);
      return li;
    }));
    sample.hidden = !sample.querySelector('li');
    result.querySelector('details').open = data.sources.length <= 3;
    result.querySelector('ul').replaceChildren(...data.sources.map(source => {
      const li = document.createElement('li');
      li.textContent = source.title + ' · ' + source.count + ' 篇';
      return li;
    }));
    result.hidden = false;
    status.textContent = data.total ? '预览已就绪。' : '没有符合条件的离线正文，请调整筛选条件。';
  }

  form.onsubmit = async event => {
    event.preventDefault();
    if (preview.disabled) return;
    const query = rules();
    const title = query.get('title');
    if (!selected.size) feedsList.querySelector('input').setCustomValidity('请至少选择一个订阅源。');
    if (!title || Array.from(title).length > 100) fields.title.setCustomValidity('请输入 1 至 100 个字符的期刊名称。');
    if (fields.since.value && fields.until.value && fields.since.value > fields.until.value) {
      fields.until.setCustomValidity('截止日期不能早于起始日期。');
    }
    if (!form.reportValidity()) return;
    const origin = document.activeElement;
    invalidate('正在预览…');
    preview.disabled = true;
    const signal = beginRequest();
    try {
      const data = await requestJSON(root + '/issue/preview?' + query, {signal});
      if (signal.aborted) return;
      renderPreview(data, query);
      reviewed = {query:query.toString(), revision:data.revision};
      download.disabled = !data.total;
      if (document.activeElement === origin || document.activeElement === document.body) {
        preview.disabled = false;
        preview.focus({preventScroll:true});
        result.scrollIntoView({block:'nearest', behavior:'instant'});
      }
    } catch (error) {
      if (!signal.aborted) failed('预览', error.status, error.message);
    } finally {
      if (!signal.aborted) preview.disabled = false;
    }
  };

  download.onclick = () => {
    if (!reviewed || download.disabled) return;
    const query = rules();
    if (!form.checkValidity() || reviewed.query !== query.toString()) {
      invalidate('选项已更改，请重新预览。');
      return;
    }
    query.set('revision', reviewed.revision);
    download.disabled = true;
    status.textContent = '请在浏览器下载列表查看进度。如需再次下载，请重新预览。';
    // An attachment streams to the browser download manager. Only inline
    // responses (including JSON errors) become frame documents.
    const attachment = document.createElement('iframe');
    attachment.hidden = true;
    attachment.setAttribute('sandbox', 'allow-same-origin allow-downloads');
    attachment.onload = () => {
      if (frame !== attachment) return;
      let code, detail;
      try {
        const doc = attachment.contentDocument;
        if (doc?.URL === 'about:blank') return;
        code = attachment.contentWindow.performance.getEntriesByType('navigation')[0]?.responseStatus;
        if (doc?.contentType === 'application/json') detail = JSON.parse(doc.body.textContent).error;
      } catch { /* A browser-generated network error can have an opaque origin. */ }
      failed('导出', code, detail || '浏览器没有收到 EPUB 文件');
    };
    frame = attachment;
    attachment.src = root + '/issue.epub?' + query;
    panel.append(attachment);
  };
}
