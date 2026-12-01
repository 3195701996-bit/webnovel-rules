(() => {
  const section = document.getElementById('komga-import');
  const comicId = section.dataset.comicId;
  const endpoint = '/api/manga/komga/' + encodeURIComponent(comicId) + '/import-local';
  const action = section.querySelector('[data-import]');
  const refresh = section.querySelector('[data-refresh]');
  const open = section.querySelector('[data-open]');
  const status = section.querySelector('[role=status]');
  let checking = 0;
  let importing = false;

  async function checkDownloads() {
    if (importing) return;
    const round = ++checking;
    action.disabled = true;
    refresh.disabled = true;
    status.textContent = '正在核对本机下载…';
    try {
      const data = await requestJSON(endpoint);
      if (round !== checking) return;
      if (data.ok !== true || data.comic_id !== comicId || typeof data.busy !== 'boolean' ||
          !Number.isSafeInteger(data.complete_books) || data.complete_books < 0) {
        throw new Error('本机下载清单无效');
      }
      action.disabled = data.busy || !data.complete_books;
      refresh.hidden = !action.disabled;
      status.textContent = data.busy ? '服务器副本正在下载或整理，请稍后再试。' :
        data.complete_books ? '将本机完整下载的 ' + data.complete_books + ' 册合为一本漫画，独立保存阅读进度。' :
        '请先完整下载至少一册。';
    } catch (error) {
      if (round !== checking) return;
      refresh.hidden = false;
      status.textContent = '无法核对下载。' + error.message;
    } finally {
      if (round === checking) refresh.disabled = false;
    }
  }

  refresh.onclick = checkDownloads;
  action.onclick = async () => {
    if (action.disabled || importing) return;
    importing = true;
    action.disabled = true;
    refresh.hidden = open.hidden = true;
    status.textContent = '正在导入本机完整下载的册…';
    try {
      const data = await requestJSON(endpoint, {method:'POST', timeout:120000});
      if (data.ok !== true || data.source !== 'local_cbz' || typeof data.created !== 'boolean' ||
          typeof data.comic_id !== 'string' || !/^[a-f0-9]{64}$/.test(data.comic_id)) {
        throw new Error('服务未返回独立本地漫画');
      }
      open.href = '/manga_detail?' + new URLSearchParams({source:'local_cbz', id:data.comic_id, catalog:'local'});
      open.hidden = false;
      status.textContent = data.created ? '已导入书架。' : '书架中已有相同的独立漫画。';
      action.disabled = false;
      if (document.hasFocus() && section.getClientRects().length &&
          (document.activeElement === action || document.activeElement === document.body)) open.focus();
    } catch (error) {
      refresh.hidden = false;
      status.textContent = '未能确认导入结果。' + error.message;
    } finally {
      importing = false;
    }
  };
  globalThis.refreshKomgaImport = checkDownloads;
  const tools = section.closest('dialog');
  function checkWhenVisible() {
    if (!document.hidden && (!tools || tools.open)) checkDownloads();
  }
  document.addEventListener('visibilitychange', checkWhenVisible);
  window.addEventListener('pageshow', event => {
    if (event.persisted) checkWhenVisible();
  });
  checkWhenVisible();
})();
