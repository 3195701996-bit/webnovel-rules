(() => {
  'use strict';
  const key = 'favorite-chapter-notifications-v1';
  const endpoint = '/api/manga/favorites/notifications';
  const script = '/static/js/favorite_notification_worker.js';
  const scope = '/static/js/favorite-notifications/';
  const toggle = document.querySelector('[data-notification-toggle]');
  const status = document.querySelector('[data-notification-status]');
  const list = document.querySelector('[data-notification-list]');
  const supported = window.isSecureContext && 'Notification' in window && navigator.serviceWorker && navigator.locks;
  const tagPrefix = 'favorite-chapter-';
  let busy = false, refreshAgain = false;
  function message(text) { if (status) status.textContent = text; }
  function cursor() { return localStorage.getItem(key); }
  function controls() {
    if (toggle) toggle.textContent = cursor() ? '关闭本机新章通知' : '开启本机新章通知';
  }
  function clear() {
    localStorage.removeItem(key);
    list?.replaceChildren();
    controls();
  }
  async function worker() {
    const reg = await navigator.serviceWorker.register(script, {scope});
    if (!reg.active) {
      const sw = reg.installing || reg.waiting;
      if (!sw) throw new Error('通知组件未就绪，请重试。');
      await new Promise((resolve, reject) => {
        const changed = () => {
          if (!['activated', 'redundant'].includes(sw.state)) return;
          sw.removeEventListener('statechange', changed);
          if (sw.state === 'activated') resolve();
          else reject(new Error('通知组件未能启动。'));
        };
        sw.addEventListener('statechange', changed);
        changed();
      });
    }
    return reg;
  }
  async function feed(after) {
    const response = await fetch(endpoint + (after ? '?' + new URLSearchParams({after}) : ''), {cache:'no-store'});
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || '无法读取新章通知。');
      error.status = response.status;
      throw error;
    }
    if (data.ok !== true || !Array.isArray(data.items) || typeof data.cursor !== 'string' ||
        typeof data.has_more !== 'boolean') throw new Error('新章通知响应无效。');
    return data;
  }
  async function showCurrent(reg) {
    if (!list) return;
    const notes = await reg.getNotifications();
    list.replaceChildren();
    if (!cursor()) return;
    for (const note of notes.filter(item => item.tag.startsWith(tagPrefix))) {
      const line = document.createElement('div');
      line.className = 'favorite-notification-item';
      if (note.icon) {
        const img = document.createElement('img');
        img.alt = ''; img.width = 40; img.height = 54; img.src = note.icon;
        line.append(img);
      }
      const link = document.createElement('a');
      link.href = note.data.href;
      link.textContent = note.title + ' · ' + note.body;
      const dismiss = document.createElement('button');
      dismiss.type = 'button'; dismiss.className = 'btn small'; dismiss.textContent = '关闭提醒';
      dismiss.onclick = () => { note.close(); line.remove(); };
      link.onclick = () => note.close();
      line.append(link, dismiss); list.append(line);
    }
  }
  async function closeNotes() {
    const reg = await navigator.serviceWorker.getRegistration(scope);
    if (reg) for (const item of await reg.getNotifications()) if (item.tag.startsWith(tagPrefix)) item.close();
  }
  async function deliver() {
    let after = cursor();
    if (!after) return;
    if (Notification.permission !== 'granted') {
      clear(); await closeNotes(); message('浏览器未授予通知权限，本机提醒已关闭。'); return;
    }
    const reg = await worker();
    while (after && cursor() === after) {
      const page = await feed(after);
      for (const item of page.items) {
        if (cursor() !== after) return;
        const params = new URLSearchParams({source:item.source, cid:item.comic_id, chapter_id:item.chapter_id,
          title:item.title, pg:'1'});
        const tag = tagPrefix + item.event_id;
        if (!(await reg.getNotifications({tag})).length) {
          if (cursor() !== after) return;
          await reg.showNotification(item.title, {body:item.label, tag, lang:'zh-CN',
            ...(item.cover ? {icon:item.cover} : {}), data:{href:'/manga_reader?' + params}});
        }
        if (cursor() !== after) return;
        localStorage.setItem(key, item.cursor);
        after = item.cursor;
      }
      if (cursor() !== after) return;
      localStorage.setItem(key, page.cursor);
      after = page.cursor;
      if (!page.has_more) break;
    }
    await showCurrent(reg);
  }
  async function refresh() {
    if (!supported || !cursor()) return;
    if (busy) { refreshAgain = true; return; }
    busy = true;
    try {
      // The device already owns these notifications. Navigating to the inbox or
      // shelf must not wait for a network response or another tab's delivery lock.
      if (Notification.permission === 'granted') {
        const existing = await navigator.serviceWorker.getRegistration(scope);
        if (existing) await showCurrent(existing);
      }
      do {
        refreshAgain = false;
        await navigator.locks.request(key, async () => {
          try { await deliver(); }
          catch (error) {
            if (error.status === 409) { clear(); await closeNotes(); }
            message(error.message);
          }
        });
        // A catalog check can finish while an earlier response is in flight.
      } while (refreshAgain && cursor());
    } catch (error) {
      message(error.message);
    } finally { busy = false; }
  }
  if (toggle) toggle.onclick = async () => {
    toggle.disabled = true;
    try {
      if (cursor()) {
        clear();
        if (supported) await navigator.locks.request(key, closeNotes);
        message('本机新章通知已关闭。');
      } else {
        if (!supported) throw new Error('当前环境不支持本机通知。请使用 HTTPS 或本机地址打开。');
        if (await Notification.requestPermission() !== 'granted') throw new Error('浏览器未授予通知权限，本机提醒保持关闭。');
        await navigator.locks.request(key, async () => {
          if (cursor()) return;
          await worker();
          const baseline = await feed(null);
          localStorage.setItem(key, baseline.cursor);
        });
        controls(); message('已开启。收藏页面或追更收件箱打开时，提醒此后确认的新章。');
      }
    } catch (error) { message(error.message); }
    finally { toggle.disabled = false; }
  };
  window.favoriteChapterNotifications = {refresh};
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) {
      controls();
      if (!cursor()) { list?.replaceChildren(); message('本机新章通知已关闭。'); }
      else {
        if (event.oldValue === null) message('本机新章通知已开启。');
        refresh();
      }
    }
  });
  window.addEventListener('pageshow', refresh);
  window.addEventListener('focus', refresh);
  // Only read local, already checked catalogs. This never schedules a source check.
  const timer = setInterval(refresh, 30_000);
  window.addEventListener('pagehide', event => { if (!event.persisted) clearInterval(timer); });
  controls();
  refresh();
})();
