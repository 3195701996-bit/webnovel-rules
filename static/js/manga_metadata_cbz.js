'use strict';

function mountMangaMetadataCbz(trigger, dialog, source, comicId, getDetail) {
  const base = '/api/manga/' + encodeURIComponent(source) + '/' + encodeURIComponent(comicId);
  const menu = trigger.closest('dialog');
  const form = dialog.querySelector('form');
  const {scope, direction} = form.elements;
  const fields = form.querySelector('fieldset');
  const submit = form.querySelector('[type=submit]');
  const cancel = form.querySelector('[data-cancel]');
  const status = form.querySelector('[role=status]');
  const mail = document.createElement('button');
  mail.type = 'button';
  mail.textContent = '发送到阅读器';
  fields.append(mail);
  mail.onclick = () => {
    const query = new URLSearchParams({direction: direction.value});
    if (scope.value) query.set('chapter_id', scope.value);
    location.assign('/reader-mail/comic/' + encodeURIComponent(source) + '/' + encodeURIComponent(comicId) + '?' + query);
  };
  let controller;
  let downloadFrame;

  trigger.onclick = async () => {
    if (dialog.open) return;
    controller?.abort();
    controller = new AbortController();
    const {signal} = controller;
    const imported = source === 'local_cbz' && getDetail()?.local_import;
    scope.replaceChildren(new Option(imported ? '整册（已导入的原书）' : '整册（所有完整下载的章节）', ''));
    direction.value = 'auto';
    cancel.textContent = '取消';
    fields.disabled = submit.disabled = true;
    status.textContent = '正在读取本地章节…';
    menu.close();
    dialog.showModal();
    try {
      // The online catalog may display a newer ID for the same label. Export the disk ID.
      const data = await requestJSON(base + '/local-media', {signal});
      if (signal.aborted || !dialog.open) return;
      if (!data.ok || !data.local_only || data.source !== source ||
          (data.comic_id !== comicId && data.comic_id !== getDetail()?.comic_id) ||
          !Array.isArray(data.media)) throw new Error('本地章节清单无效');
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
      status.textContent = available ? '' : '还没有完整下载的章节。';
    } catch (error) {
      if (signal.aborted || !dialog.open) return;
      fields.disabled = submit.disabled = !imported;
      status.textContent = '读取本地章节失败：' + error.message +
        (imported ? '。仍可导出已导入的整册。' : '。请重新打开导出窗口再试。');
    }
  };

  function removeDownloadFrame() {
    downloadFrame?.remove();
    downloadFrame = null;
  }

  function downloadAttachment(url) {
    // Attachment responses go to the download manager. Only an inline response (e.g. a
    // JSON error) commits a document here; load is never a download-completion signal.
    const frame = document.createElement('iframe');
    frame.hidden = true;
    frame.setAttribute('sandbox', 'allow-same-origin allow-downloads');
    frame.onload = () => {
      if (downloadFrame !== frame) return;
      let reason = '浏览器未收到 CBZ 文件';
      try {
        const doc = frame.contentDocument;
        if (doc?.URL === 'about:blank') return;
        const code = frame.contentWindow.performance?.getEntriesByType?.('navigation')?.[0]?.responseStatus;
        if (code >= 400) reason = 'HTTP ' + code;
        if (doc?.contentType === 'application/json') {
          const data = JSON.parse((doc.querySelector('pre') || doc.body).textContent);
          if (data.error) reason = code >= 400 ? reason + ' · ' + data.error : data.error;
        }
      } catch { /* Browser-generated error documents may be inaccessible. */ }
      status.textContent = '导出失败：' + reason;
      removeDownloadFrame();
      submit.disabled = false;
    };
    downloadFrame = frame;
    fields.disabled = false;
    cancel.textContent = '关闭';
    status.textContent = '准备期间可关闭窗口或更改选项取消。下载开始后，可在浏览器下载列表查看或取消。';
    frame.src = url;
    dialog.append(frame);
  }

  form.onchange = () => {
    if (!downloadFrame) return;
    removeDownloadFrame();
    submit.disabled = false;
    cancel.textContent = '取消';
    status.textContent = '';
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (!dialog.open || submit.disabled) return;
    const {signal} = controller;
    const query = new URLSearchParams({direction:direction.value});
    if (scope.value) query.set('chapter_id', scope.value);
    const name = [getDetail()?.title || comicId, scope.value && scope.selectedOptions[0].text]
      .filter(Boolean).join(' · ').replace(/[\\/:*?"<>|\x00-\x1f]/g, '_');
    fields.disabled = submit.disabled = true;
    cancel.textContent = '取消';
    const url = base + '/metadata-cbz?' + query;
    if (!window.isSecureContext || typeof window.showSaveFilePicker !== 'function' ||
        typeof window.ReadableStream?.prototype.pipeTo !== 'function') {
      downloadAttachment(url);
      return;
    }
    const mime = 'application/vnd.comicbook+zip';
    status.textContent = '请选择保存位置…';
    let handle;
    let response;
    try {
      handle = await window.showSaveFilePicker({
        suggestedName: name.slice(0, 100) + '-书目版.cbz',
        types: [{description:'漫画 CBZ', accept:{[mime]:['.cbz']}}],
      });
      if (signal.aborted) return;
      status.textContent = '正在导出 CBZ…';
      response = await fetch(url, {signal});
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error('HTTP ' + response.status + (data.error ? ' · ' + data.error : ''));
      }
      if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime)
        throw new Error('服务器未返回 CBZ 文件');
      if (!response.body || response.headers.get('Content-Length') === '0')
        throw new Error('CBZ 文件为空');
      await response.body.pipeTo(await handle.createWritable(), {signal});
      if (signal.aborted) return;
      status.textContent = 'CBZ 已保存。';
      cancel.textContent = '关闭';
    } catch (error) {
      if (signal.aborted) return;
      // An embedded/mobile browser may expose the picker but forbid opening it.
      // Only switch before requesting the archive; never repack a failed transfer.
      if (!handle && ['SecurityError', 'NotSupportedError'].includes(error.name)) {
        downloadAttachment(url);
        return;
      }
      response?.body?.cancel().catch(() => {});
      status.textContent = error.name === 'AbortError'
        ? '已取消保存。' : '导出失败：' + error.message;
    } finally {
      if (!signal.aborted && dialog.open && !downloadFrame) fields.disabled = submit.disabled = false;
    }
  };
  function returnToMenu() {
    controller?.abort();
    removeDownloadFrame();
    dialog.close();
    menu.showModal();
    trigger.focus();
  }
  cancel.onclick = returnToMenu;
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    returnToMenu();
  });
}
