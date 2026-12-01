// Receipts belong to this visit. Each removed favorite keeps its own deadline.
function shelfFavoriteFocus(key) {
  const card = Array.from(document.querySelectorAll('.favorite-manga-card')).find(
    node => !node.hidden && node._favoriteKey === key);
  return card?.querySelector('.favorite-manga-remove') || document.getElementById('btn-favorite-manga-refresh');
}

function bindFavoriteRemoval(panel, reload, {focusTarget = shelfFavoriteFocus, confirmRemoval = true} = {}) {
  const busy = new Set();
  let visit = 0;

  function notice(title) {
    const row = document.createElement('div');
    const message = document.createElement('span');
    message.setAttribute('role', 'status');
    row.append(message);
    panel.append(row);
    return {row, message, title};
  }

  function finish(item, text, key, returnFocus = false) {
    const {row, message} = item;
    if (!row.isConnected) return;
    if (row.contains(document.activeElement) || (returnFocus && document.activeElement === document.body)) {
      focusTarget(key).focus();
    }
    row.querySelector('button')?.remove();
    message.textContent = '《' + item.title + '》' + text;
    setTimeout(() => row.remove(), 5500);
  }

  async function request(url, options) {
    const response = await fetch(url, {...options, cache:'no-store'});
    const data = await response.json().catch(() => null);
    if (!response.ok || data?.ok !== true) {
      throw Object.assign(new Error(data?.error || '未收到有效的服务端确认。'), {status:response.status});
    }
    return data;
  }

  function offer(item, url, data, deadline, key, sourceButton) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn small';
    button.textContent = '撤销';
    button.setAttribute('aria-label', '撤销取消收藏《' + item.title + '》');
    const remaining = () => deadline - performance.now();
    const expire = () => finish(item, '的撤销时间已过。');
    item.message.textContent = '已取消收藏《' + item.title + '》。本地下载和阅读记录已保留，' + Math.ceil(remaining() / 1000) + ' 秒内可撤销。';
    item.row.append(button);
    if (document.activeElement === sourceButton || document.activeElement === document.body) button.focus();
    const timer = setTimeout(expire, Math.max(0, remaining()));
    button.onclick = async () => {
      if (button.disabled) return;
      clearTimeout(timer);
      if (remaining() <= 0) { expire(); return; }
      const restoreFocus = document.activeElement === button;
      button.disabled = true;
      sourceButton.inert = true;
      item.message.textContent = '正在恢复《' + item.title + '》的收藏…';
      try {
        const result = await request(url + '/undo', {method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({undo_token:data.undo_token})}).finally(() => { sourceButton.inert = false; });
        if (result.restored !== true) throw Error('未收到恢复确认。');
        if (!item.row.isConnected) return;
        const state = await reload();
        if (!item.row.isConnected) return;
        finish(item, state === null ? '已恢复收藏。收藏状态暂时无法刷新。' : '已恢复收藏。', key, restoreFocus);
      } catch (error) {
        if (!item.row.isConnected) return;
        if (error.status === 409 || error.status === 410) {
          await reload();
          finish(item, '：' + error.message, key, restoreFocus);
        } else {
          item.message.textContent = '未能确认《' + item.title + '》是否恢复，请刷新核对，或在期限内重试。';
          if (remaining() <= 0) { finish(item, '的撤销结果未确认，请刷新收藏核对。', undefined, restoreFocus); return; }
          button.disabled = false;
          if (restoreFocus && document.activeElement === document.body) button.focus();
          setTimeout(() => { if (button.isConnected && !button.disabled) expire(); }, remaining());
        }
      }
    };
  }

  window.addEventListener('pagehide', () => {
    ++visit;
    busy.clear();
    panel.replaceChildren();
  });
  window.addEventListener('pageshow', event => { if (event.persisted) reload(); });

  return async function remove(comic, sourceButton, key) {
    if (busy.has(key)) return;
    const title = comic.title || comic.comic_id;
    if (confirmRemoval && !confirm('取消收藏《' + title + '》？')) return;
    const url = '/api/manga/favorites/' + encodeURIComponent(comic.source) + '/' + encodeURIComponent(comic.comic_id);
    const currentVisit = visit;
    busy.add(key);
    sourceButton.disabled = true;
    const sent = performance.now();
    let needsFocus = false;
    let acknowledged = false;
    try {
      const data = await request(url + '?undo=1', {method:'DELETE'});
      if (visit !== currentVisit) return;
      if (data.removed === false) {
        finish(notice(title), '已经不在收藏中。');
        needsFocus = true;
      } else {
        if (data.removed !== true || typeof data.undo_token !== 'string' || !data.undo_token ||
            !Number.isFinite(data.expires_at) || !(Number.isFinite(data.undo_seconds) && data.undo_seconds > 0))
          throw Error('缺少撤销凭据。');
        const windowMs = data.undo_seconds * 1000;
        const received = performance.now();
        const roundTrip = received - sent;
        const sinceCommit = Date.now() - (data.expires_at * 1000 - windowMs);
        // The commit was between send and receipt. If clocks disagree, count from send.
        const age = sinceCommit >= 0 && sinceCommit <= roundTrip ? sinceCommit : roundTrip;
        const deadline = received + windowMs - age;
        if (deadline > received) {
          offer(notice(title), url, data, deadline, key, sourceButton);
        } else {
          finish(notice(title), '已取消收藏，撤销时间已过。');
          needsFocus = true;
        }
      }
      acknowledged = true;
    } catch (error) {
      if (visit !== currentVisit) return;
      finish(notice(title), '的取消结果未确认，请刷新收藏核对。');
      if (document.activeElement === document.body && sourceButton.isConnected) {
        sourceButton.disabled = false;
        sourceButton.focus();
      }
    }
    sourceButton.disabled = false;
    try {
      if (acknowledged) await reload();
      if (visit === currentVisit && needsFocus && document.activeElement === document.body) focusTarget().focus();
    } finally {
      if (visit === currentVisit) busy.delete(key);
    }
  };
}
