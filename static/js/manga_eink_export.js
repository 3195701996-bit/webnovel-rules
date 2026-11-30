'use strict';

function mountMangaEinkExport(trigger, dialog, source, comicId, getDetail) {
  const base = '/api/manga/' + encodeURIComponent(source) + '/' + encodeURIComponent(comicId);
  const menu = trigger.closest('dialog');
  const form = dialog.querySelector('form');
  const {scope, preset, width, height, palette, format, direction} = form.elements;
  const fields = form.querySelector('fieldset');
  const submit = form.querySelector('[type=submit]');
  const reload = form.querySelector('[data-reload]');
  const status = form.querySelector('[role=status]');
  let inventory;
  let downloadFrame;

  async function loadChapters() {
    inventory?.abort();
    inventory = new AbortController();
    const {signal} = inventory;
    const imported = source === 'local_cbz' && getDetail()?.local_import === true;
    scope.replaceChildren(new Option(imported ? '整本（已导入的原书）' : '整本（本地完整章节）', ''));
    fields.disabled = submit.disabled = true;
    reload.hidden = true;
    status.textContent = '正在读取本地章节…';
    try {
      const data = await requestJSON(base + '/local-media', {signal});
      if (signal.aborted) return;
      if (!data.ok || !data.local_only || data.source !== source || !data.comic_id ||
          (data.comic_id !== comicId && data.comic_id !== getDetail()?.comic_id) || !Array.isArray(data.media)) {
        throw new Error('本地章节清单无效');
      }
      const complete = data.media.filter(row => row.downloaded === true && !row.partial && row.id);
      const labels = complete.map(row => [row.group, row.name || row.id].filter(Boolean).join(' · '));
      const counts = new Map();
      for (const label of labels) counts.set(label, (counts.get(label) || 0) + 1);
      const options = document.createDocumentFragment();
      complete.forEach((row, i) => {
        const label = labels[i];
        options.append(new Option(counts.get(label) > 1 ? label + '（' + row.id + '）' : label, row.id));
      });
      scope.append(options);
      const available = imported || complete.length > 0;
      fields.disabled = submit.disabled = !available;
      status.textContent = available ? '' : '暂无完整的本地章节。请先下载或导入漫画。';
      reload.hidden = available;
    } catch (error) {
      if (signal.aborted) return;
      fields.disabled = submit.disabled = !imported;
      status.textContent = '读取本地章节失败：' + error.message + (imported ? '。仍可导出已导入的整本漫画。' : '');
      reload.hidden = false;
    }
  }

  trigger.onclick = () => {
    if (dialog.open) return;
    form.reset();
    menu.close();
    dialog.showModal();
    loadChapters();
  };
  reload.onclick = loadChapters;

  preset.onchange = () => {
    const settings = preset.selectedOptions[0].dataset;
    if (preset.value !== 'custom') {
      width.value = settings.width;
      height.value = settings.height;
      palette.value = settings.palette;
    } else {
      width.focus();
    }
  };
  for (const input of [width, height, palette]) {
    input.oninput = () => { preset.value = 'custom'; };
  }

  function clearDownload() {
    downloadFrame?.remove();
    downloadFrame = null;
  }

  form.onsubmit = event => {
    event.preventDefault();
    if (!dialog.open || submit.disabled || !form.reportValidity()) return;
    const query = new URLSearchParams({
      width: width.valueAsNumber, height: height.valueAsNumber,
      palette: palette.value, format: format.value, direction: direction.value,
    });
    if (scope.value) query.set('chapter_id', scope.value);
    fields.disabled = submit.disabled = true;
    reload.hidden = true;
    status.textContent = '已提交导出请求。准备期间请保留此窗口，开始下载后可在浏览器下载列表查看进度。';

    // One navigation streams the attachment to the browser. Only an inline
    // response (such as a JSON error) commits a document in this frame.
    const frame = document.createElement('iframe');
    frame.hidden = true;
    frame.setAttribute('sandbox', 'allow-same-origin allow-downloads');
    function failed(reason) {
      if (downloadFrame !== frame) return;
      clearDownload();
      status.textContent = '导出失败：' + reason;
      fields.disabled = submit.disabled = false;
    }
    frame.onload = () => {
      if (downloadFrame !== frame) return;
      let reason = '未收到导出文件，请检查连接后重试。';
      try {
        const doc = frame.contentDocument;
        if (doc?.URL === 'about:blank') return;
        const code = frame.contentWindow.performance.getEntriesByType('navigation')[0]?.responseStatus;
        if (code >= 400) reason = 'HTTP ' + code;
        if (doc?.contentType === 'application/json') {
          const data = JSON.parse((doc.querySelector('pre') || doc.body).textContent);
          if (data.error) reason = code >= 400 ? reason + ' · ' + data.error : data.error;
        }
      } catch { /* A browser-generated network error may have an opaque origin. */ }
      failed(reason);
    };
    frame.onerror = () => failed('网络连接失败，请重试。');
    downloadFrame = frame;
    frame.src = base + '/eink-export?' + query;
    dialog.append(frame);
  };

  function returnToMenu() {
    inventory?.abort();
    clearDownload();
    dialog.close();
    menu.showModal();
    trigger.focus();
  }
  form.querySelector('[data-close]').onclick = returnToMenu;
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    returnToMenu();
  });
}
