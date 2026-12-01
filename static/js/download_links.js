(() => {
  const panel = document.getElementById('download-links');
  const input = panel.querySelector('textarea'), preview = panel.querySelector('[type=submit]');
  const section = panel.querySelector('section'), list = panel.querySelector('ol');
  const status = panel.querySelector('[role=status]'), confirm = panel.querySelector('[data-confirm]');
  const all = panel.querySelector('[data-all]'), template = panel.querySelector('template');
  const accepted = new Set(), sentByRow = new Map();
  let rows = [], pendingPreview = null, submitting = false;

  // Keep this visit's confirmed receipts when the reader inspects a queue entry and comes back.
  const saved = history.state?.downloadLinks;
  if (saved?.text) {
    input.value = saved.text;
    panel.open = saved.open;
    for (const [slot, work] of saved.sent) {
      sentByRow.set(slot, work);
      accepted.add(identity(work));
    }
    status.textContent = '链接已保留，可重新预览后继续。';
  }
  window.addEventListener('pagehide', () => {
    const sent = Array.from(sentByRow, ([slot, {kind, key, source, source_name, title}]) =>
      [slot, {kind, key, source, source_name, title}]);
    const downloadLinks = sent.length && input.value ? {sent, text:input.value, open:panel.open} : null;
    history.replaceState({...history.state, downloadLinks}, '');
  });

  function identity(work) {
    return JSON.stringify([work.kind, work.source, work.key]);
  }

  function queueTarget(work) {
    if (!work || work.error || !work.source || !work.key || !work.body ||
        typeof work.body !== 'object' || Array.isArray(work.body)) return false;
    if (work.kind === 'novel') return work.endpoint === '/api/tasks';
    return work.kind === 'manga' && typeof work.endpoint === 'string' &&
      /^\/api\/manga\/[^/?#\\]+\/[^/?#\\]+\/download$/.test(work.endpoint);
  }

  function describe(work) {
    return [work.kind === 'manga' ? '漫画' : '小说', work.source_name || work.source].join(' · ');
  }

  function makeRow(item, index, url, slot) {
    const el = template.content.firstElementChild.cloneNode(true);
    const check = el.querySelector('[data-pick]'), select = el.querySelector('select'), retry = el.querySelector('[data-retry]');
    const sent = sentByRow.get(slot);
    const options = !sent && Array.isArray(item.options) ? item.options.filter(queueTarget) : [];
    const work = sent || (queueTarget(item) && !options.length ? item : null);
    const row = {el, check, select, retry, item, work, slot, sent:!!sent, error:'', outcome:el.querySelector('[data-outcome]')};
    el.querySelector('[data-url]').textContent = url;
    row.outcome.id = 'download-link-outcome-' + index;
    check.setAttribute('aria-describedby', row.outcome.id);
    if (options.length) {
      select.parentElement.hidden = false;
      select.add(new Option('请选择来源', ''));
      options.forEach((work, i) => {
        const sameName = options.filter(other => other !== work && describe(other) === describe(work));
        const label = [describe(work)];
        if (sameName.length && work.source_name !== work.source) label.push(work.source);
        label.push(work.title);
        if (sameName.some(other => other.source === work.source && other.title === work.title)) label.push(work.key);
        select.add(new Option(label.join(' · '), String(i)));
      });
      select.onchange = () => {
        row.work = select.value === '' ? null : options[Number(select.value)];
        check.checked = false;
        row.error = '';
        sync();
      };
    }
    check.onchange = sync;
    retry.onclick = () => row.error ? submit([row]) : resolve([url], index);
    return row;
  }

  function sync() {
    const seen = new Map(), busy = submitting || !!pendingPreview;
    let ready = 0, selected = 0;
    rows.forEach((row, i) => {
      const {el, check, select, retry, work, item} = row;
      const key = work && identity(work);
      const first = key && seen.get(key);
      if (work && !first) seen.set(key, i + 1);
      const already = work && accepted.has(key);
      const eligible = work && !already && !first;
      if (!eligible) check.checked = false;
      if (eligible) { ready++; if (check.checked) selected++; }
      check.disabled = busy || !eligible;
      select.disabled = busy || row.sent;
      el.querySelector('strong').textContent = work?.title || item.title || '第 ' + (i + 1) + ' 条链接';
      el.querySelector('[data-description]').textContent = work ? describe(work) : '';
      const unresolved = !work && select.parentElement.hidden;
      const error = row.error || (unresolved && (item.error || '没有可用的下载来源。'));
      row.outcome.textContent = row.sent ? '已加入下载队列' : already ? '同一作品已加入下载队列'
        : first ? '与第 ' + first + ' 项为同一作品' : error || (!work ? '请选择此次下载使用的来源。' : '');
      el.toggleAttribute('data-error', !!error && !already && !first);
      retry.hidden = !error || !!already || !!first;
      retry.textContent = row.error ? '重试此项' : '重新识别';
      retry.disabled = busy;
    });
    all.checked = ready > 0 && ready === selected;
    all.indeterminate = selected > 0 && selected < ready;
    all.disabled = busy || !ready;
    confirm.disabled = busy || !selected;
    confirm.textContent = '确认加入下载队列（' + selected + '）';
    input.readOnly = submitting;
    preview.disabled = busy;
    section.hidden = !rows.length;
  }

  function discardPreview() {
    pendingPreview?.abort();
    pendingPreview = null;
    rows = [];
    list.replaceChildren();
    status.textContent = '';
    sync();
  }

  async function resolve(links, index) {
    if (submitting || pendingPreview) return;
    if (!links.length || links.length > 100) {
      status.textContent = links.length ? '输入了 ' + links.length + ' 行，每次最多可预览 100 行。' : '请先输入作品链接。';
      input.focus();
      return;
    }
    const controller = new AbortController();
    pendingPreview = controller;
    status.textContent = '正在识别链接…';
    sync();
    try {
      const data = await requestJSON('/api/download-links/preview', {
        method:'POST', body:{links}, signal:controller.signal, timeout:60000
      });
      if (controller.signal.aborted) return;
      if (!Array.isArray(data.items) || data.items.length !== links.length ||
          data.items.some(item => !item || typeof item.url !== 'string')) throw Error(data.error || '链接预览响应不完整。');
      if (index === undefined) {
        const occurrences = new Map();
        rows = data.items.map((item, i) => {
          const url = links[i], n = occurrences.get(url) || 0;
          occurrences.set(url, n + 1);
          return makeRow(item, i, url, JSON.stringify([url, n]));
        });
        list.replaceChildren(...rows.map(row => row.el));
      } else {
        const row = makeRow(data.items[0], index, links[0], rows[index].slot);
        rows[index].el.replaceWith(row.el);
        rows[index] = row;
      }
      status.textContent = '已预览 ' + rows.length + ' 项。';
    } catch (error) {
      if (controller.signal.aborted) return;
      if (index !== undefined) rows[index].item.error = error.message;
      status.textContent = '预览失败。' + error.message;
    } finally {
      if (pendingPreview === controller) {
        pendingPreview = null;
        sync();
        if (index !== undefined) {
          const row = rows[index];
          if (!row.select.parentElement.hidden) row.select.focus();
          else if (!row.check.disabled) row.check.focus();
          else if (!row.retry.hidden) row.retry.focus();
        }
      }
    }
  }

  async function submit(chosen) {
    if (submitting || pendingPreview || !chosen.length) return;
    submitting = true;
    sync();
    let successes = 0, failures = 0;
    const attempted = new Set();
    for (const row of chosen) {
      const work = row.work;
      if (!work) continue;
      const key = identity(work);
      if (accepted.has(key) || attempted.has(key)) continue;
      attempted.add(key);
      status.textContent = '正在加入队列 · ' + work.title;
      try {
        const result = await requestJSON(work.endpoint, {method:'POST', body:work.body});
        if (result.error || !(work.kind === 'novel' ? result.id : result.ok === true)) {
          throw Error(result.error || '队列未确认加入，请检查下载任务后重试。');
        }
        accepted.add(key);
        sentByRow.set(row.slot, work);
        row.sent = true;
        row.error = '';
        successes++;
      } catch (error) {
        row.error = error.message;
        failures++;
      }
      sync();
    }
    submitting = false;
    sync();
    status.textContent = '本次已加入 ' + successes + ' 项' + (failures ? '，失败 ' + failures + ' 项，可逐项重试。' : '。');
    if (panel.open && document.activeElement === document.body) {
      (chosen.find(row => row.error)?.retry || status).focus();
    }
    if (successes) tasksPoller.kick();
  }

  input.addEventListener('input', discardPreview);
  panel.querySelector('form').onsubmit = event => {
    event.preventDefault();
    resolve(input.value.split(/\r\n?|\n/).map(line => line.trim()).filter(Boolean));
  };
  all.onchange = () => {
    for (const row of rows) if (!row.check.disabled) row.check.checked = all.checked;
    sync();
  };
  confirm.onclick = () => submit(rows.filter(row => row.check.checked && !row.check.disabled));

  function append(text) {
    panel.open = true;
    if (submitting || !text.trim()) return;
    input.value = [input.value.trimEnd(), text.trim()].filter(Boolean).join('\n');
    discardPreview();
    input.focus();
  }

  document.addEventListener('paste', event => {
    if (event.defaultPrevented || event.target.closest?.('input,textarea,select,[contenteditable=true]')) return;
    const text = event.clipboardData?.getData('text/plain') || '';
    if (!/https?:\/\/|^\/(?:manga|novel)_detail\?/im.test(text)) return;
    event.preventDefault();
    append(text);
  });
  function hasLinks(event) {
    return ['text/uri-list', 'text/plain'].some(type => event.dataTransfer?.types.includes(type));
  }
  document.addEventListener('dragover', event => {
    if (hasLinks(event)) event.preventDefault();
  });
  document.addEventListener('drop', event => {
    if (!hasLinks(event)) return;
    event.preventDefault();
    const urls = event.dataTransfer.getData('text/uri-list').split(/\r\n?|\n/).filter(line => line && !line.startsWith('#'));
    append(urls.length ? urls.join('\n') : event.dataTransfer.getData('text/plain'));
  });
  sync();
})();
