'use strict';

function mountMangaFavoriteAutoDownload(panel, favoriteButton, source, comicId) {
  const url = '/api/manga/favorites/' + encodeURIComponent(source) + '/'
    + encodeURIComponent(comicId) + '/auto-download';
  const toggle = panel.querySelector('[role=switch]');
  const help = panel.querySelector('#auto-download-help');
  const actions = panel.querySelector('.auto-download-actions');
  const rules = actions.querySelector('details');
  const status = panel.querySelector('[role=status]');
  const retry = panel.querySelector('[data-retry]');
  let generation = 0;

  async function request(enabled) {
    const current = generation;
    const writing = typeof enabled === 'boolean';
    toggle.disabled = true;
    retry.disabled = true;
    status.textContent = writing ? '正在保存设置…' : '正在读取设置…';
    try {
      const state = await requestJSON(url, writing
        ? {method:'POST', body:{enabled}, button:favoriteButton}
        : {method:'GET'});
      // The favorite may have been removed and added again during this read.
      if (current !== generation) return;
      if (state.available === false) {
        panel.hidden = true;
        return;
      }
      if (state.available !== true || typeof state.enabled !== 'boolean' ||
          typeof state.baseline_pending !== 'boolean' || !Number.isSafeInteger(state.pending_count) ||
          state.pending_count < 0 || typeof state.last_error !== 'string' || state.ok === false) {
        throw new Error(state.error || '服务器返回的设置不完整');
      }
      toggle.setAttribute('aria-checked', String(state.enabled));
      toggle.textContent = state.enabled ? '已开启' : '已关闭';
      const justDisabled = writing && !state.enabled;
      help.hidden = state.enabled || justDisabled;
      actions.hidden = !help.hidden;
      rules.hidden = !state.enabled;
      if (!state.enabled) rules.open = false;
      toggle.setAttribute('aria-describedby', help.hidden ? 'auto-download-status' : 'auto-download-help');
      const notes = [];
      if (state.enabled) notes.push(state.baseline_pending
        ? '等待下次成功检查建立基线。以前看过目录，也从这次检查开始记录。'
        : '基线已建立。发现新章或番外时会自动下载。');
      if (justDisabled) notes.push('已停止自动下载新章。已有任务仍可在下载页管理。');
      if (state.pending_count) notes.push('待入队 ' + state.pending_count + ' 章。');
      if (state.last_error) notes.push('上次错误：' + state.last_error);
      if (state.enabled && (state.pending_count || state.last_error)) notes.push('下一轮检查时重试。');
      status.textContent = notes.join(' ');
      panel.hidden = false;
      toggle.hidden = false;
      toggle.disabled = false;
      retry.hidden = true;
    } catch (error) {
      if (current !== generation) return;
      // Older servers may lack the route. A missing book has no setting either.
      if (!writing && (error.status === 404 || error.status === 410)) {
        panel.hidden = true;
        return;
      }
      panel.hidden = false;
      toggle.hidden = true;
      help.hidden = true;
      actions.hidden = true;
      status.textContent = (writing ? '未能确认保存结果：' : '设置读取失败：') + error.message;
      retry.hidden = false;
      retry.disabled = false;
    }
  }

  toggle.onclick = () => {
    if (panel.hidden || toggle.hidden || toggle.disabled || favoriteButton.disabled) return;
    return request(toggle.getAttribute('aria-checked') !== 'true');
  };
  retry.onclick = () => {
    if (panel.hidden || retry.hidden || retry.disabled || favoriteButton.disabled) return;
    return request();
  };
  return function syncAutoDownload(eligible) {
    generation++;
    panel.hidden = true;
    toggle.hidden = true;
    toggle.disabled = true;
    retry.hidden = true;
    if (eligible) return request();
  };
}
