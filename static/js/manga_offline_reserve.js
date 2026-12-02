function mangaReservePath(source, work) {
  return '/api/manga/' + encodeURIComponent(source) + '/' + encodeURIComponent(work) + '/offline-reserve';
}

async function mangaReserveRequest(path, body) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const options = {cache: 'no-store', signal: controller.signal};
    if (body !== undefined) Object.assign(options, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
    });
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok || !data.ok) throw Error(data.error || '无法读取离线备读状态');
    return data;
  } finally {
    clearTimeout(timeout);
  }
}

function mountMangaOfflineReserve(panel, path) {
  const toggle = panel.querySelector('[role=switch]');
  const status = panel.querySelector('[role=status]');
  const retry = panel.querySelector('[data-refresh]');
  let busy = false;
  let enabled = false;
  async function update(body) {
    if (busy) return;
    busy = true;
    toggle.disabled = retry.disabled = true;
    try {
      const data = await mangaReserveRequest(path, body);
      panel.hidden = !data.available && !data.enabled;
      enabled = data.enabled;
      toggle.setAttribute('aria-checked', String(enabled));
      toggle.textContent = enabled ? '已开启' : '已关闭';
      const messages = {
        queued: '已加入下载队列。', partial: '仍有缺页，可在下载页继续。',
        offline: '等待联网后继续。', paused: '下载已暂停，可在下载页继续。',
        ready: '已可离线阅读。', end: '已到目录末尾。', unavailable: '来源暂时无法下载。'
      };
      const count = data.requested.length;
      status.textContent = enabled
        ? ['保存在' + data.storage + '。', count ? '完整 ' + data.complete.length + ' / ' + count + ' 话。' : '',
           messages[data.state] || '打开在线章节后开始。'].join('')
        : '在线阅读时，自动备好接下来的两整话。';
      retry.hidden = !enabled;
      toggle.disabled = !data.available && !enabled;
    } catch {
      panel.hidden = false;
      retry.hidden = false;
      status.textContent = (body ? '设置结果待核对。' : '') + '读取失败，请刷新状态。';
    } finally {
      busy = false;
      retry.disabled = false;
    }
  }
  toggle.onclick = () => update({enabled: !enabled});
  retry.onclick = () => update();
  return () => update();
}

function createMangaOfflineReserve(path) {
  let enabled, busy = false, closed = false, last = null, pending = null;
  async function deliver() {
    if (busy || closed) return;
    busy = true;
    try {
      while (pending && !closed) {
        const selection = pending;
        pending = null;
        if (enabled === undefined) enabled = (await mangaReserveRequest(path)).enabled;
        if (enabled && last === selection && !closed) {
          const result = await mangaReserveRequest(path + '/advance', selection);
          enabled = result.enabled;
        }
      }
    } catch {
      // Re-entering a chapter or reconnecting retries the latest window.
    } finally {
      busy = false;
      if (pending && !closed) void deliver();
    }
  }
  function retry() {
    enabled = undefined;
    pending = last;
    void deliver();
  }
  window.addEventListener('online', retry);
  return {
    configured(value) {
      if (typeof value === 'boolean') enabled = value;
    },
    select() { last = pending = null; },
    shown(current, next, title, cover) {
      if (closed || !current || last?.chapter_id === current) return;
      last = pending = {chapter_id: current, next_ids: next, title, cover};
      void deliver();
    },
    leave() {
      closed = true;
      window.removeEventListener('online', retry);
      last = pending = null;
    }
  };
}
