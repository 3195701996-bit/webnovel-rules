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
  let controller;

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
    status.textContent = '正在准备 CBZ…';
    try {
      const response = await fetch(base + '/metadata-cbz?' + query, {signal});
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || 'HTTP ' + response.status);
      }
      if (response.headers.get('Content-Type')?.split(';')[0].trim() !== 'application/vnd.comicbook+zip')
        throw new Error('服务器未返回 CBZ 文件');
      const file = await response.blob();
      if (signal.aborted || !dialog.open) return;
      if (!file.size) throw new Error('CBZ 文件为空');
      const url = URL.createObjectURL(file);
      const link = document.createElement('a');
      link.href = url;
      link.download = name.slice(0, 100) + '-书目版.cbz';
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      status.textContent = '已交给浏览器下载，可在下载列表查看。';
      cancel.textContent = '关闭';
    } catch (error) {
      if (!signal.aborted && dialog.open) status.textContent = '导出失败：' + error.message;
    } finally {
      if (!signal.aborted && dialog.open) fields.disabled = submit.disabled = false;
    }
  };
  function returnToMenu() {
    controller?.abort();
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
