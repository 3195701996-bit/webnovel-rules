'use strict';

function mountMangaVolumeExport(trigger, dialog, source, comicId) {
  const url = '/api/manga/' + encodeURIComponent(source) + '/' + encodeURIComponent(comicId) + '/volume-export';
  const menu = trigger.closest('dialog');
  const form = dialog.querySelector('form');
  const volumes = form.querySelector('[data-volumes]');
  const formats = form.querySelector('[data-formats]');
  const status = form.querySelector('[role=status]');
  const summary = form.querySelector('[data-summary]');
  const refresh = form.querySelector('[data-refresh]');
  const submit = form.querySelector('[type=submit]');
  form.action = url;
  let controller, frame;

  function removeFrame() {
    frame?.remove();
    frame = null;
  }
  function check(container, name, value, text, disabled = false) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.name = name;
    input.value = value;
    input.disabled = disabled;
    label.append(input, text);
    container.append(label);
    return input;
  }
  function updateSelection() {
    const count = volumes.querySelectorAll(':checked').length * formats.querySelectorAll(':checked').length;
    summary.textContent = count ? 'ZIP 内将包含 ' + count + ' 个文件，每卷每种格式各一份。' : '';
    submit.disabled = !count || !form.elements.revision.value;
  }
  async function load() {
    controller?.abort();
    controller = new AbortController();
    const {signal} = controller;
    removeFrame();
    volumes.replaceChildren();
    formats.replaceChildren();
    form.elements.revision.value = '';
    updateSelection();
    refresh.hidden = true;
    status.textContent = '正在核对本地卷册…';
    try {
      const data = await requestJSON(url, {signal, cache:'no-store'});
      if (signal.aborted) return;
      const names = new Set();
      const duplicates = new Set();
      for (const row of data.volumes) {
        if (names.has(row.label)) duplicates.add(row.label);
        names.add(row.label);
      }
      for (const row of data.volumes) {
        const name = duplicates.has(row.label) ? row.label + '（' + row.chapters[0].id + '）' : row.label;
        const range = row.chapters.length + ' 章 · ' + row.pages + ' 页';
        check(volumes, 'volumes', row.id, name + ' · ' + range +
          (row.missing ? ' · 缺 ' + row.missing + ' 章完整下载' : ''), !!row.missing);
        const details = document.createElement('details');
        const heading = document.createElement('summary');
        const chapters = document.createElement('ul');
        heading.textContent = '查看章节范围';
        for (const chapter of row.chapters) {
          const li = document.createElement('li');
          li.textContent = chapter.name + (chapter.available ? '' : ' · 缺完整下载');
          chapters.append(li);
        }
        details.append(heading, chapters);
        volumes.append(details);
      }
      for (const [value, label] of Object.entries(data.formats)) {
        check(formats, 'formats', value, label).checked = value === 'cbz';
      }
      form.elements.revision.value = data.revision;
      status.textContent = data.volumes.some(v => !v.missing) ? '' : '本地还没有可完整导出的卷册。';
      updateSelection();
    } catch (error) {
      if (signal.aborted) return;
      status.textContent = '读取卷册失败：' + error.message;
      refresh.hidden = false;
    }
  }
  form.onchange = () => {
    removeFrame();
    if (form.elements.revision.value) status.textContent = '';
    updateSelection();
  };
  form.onsubmit = event => {
    if (submit.disabled) {
      event.preventDefault();
      return;
    }
    removeFrame();
    // A native form attachment streams large archives directly to the download manager.
    const target = document.createElement('iframe');
    target.hidden = true;
    target.name = 'manga-volume-attachment';
    target.setAttribute('sandbox', 'allow-same-origin allow-downloads');
    target.onload = () => {
      if (frame !== target) return;
      let message = '浏览器未收到组合包';
      try {
        const doc = target.contentDocument;
        if (doc?.URL === 'about:blank') return;
        const response = JSON.parse(doc.body.textContent);
        message = response.error || message;
        const code = target.contentWindow.performance.getEntriesByType('navigation')[0]?.responseStatus;
        if (code === 409) form.elements.revision.value = '';
      } catch { /* Browsers can hide the body of failed navigations. */ }
      status.textContent = message;
      refresh.hidden = false;
      removeFrame();
      updateSelection();
    };
    frame = target;
    dialog.append(target);
    form.target = target.name;
    submit.disabled = true;
    status.textContent = '正在准备组合包。下载开始后可在浏览器的下载列表查看。';
  };
  trigger.onclick = () => {
    menu.close();
    dialog.showModal();
    load();
  };
  function close() {
    controller?.abort();
    removeFrame();
    dialog.close();
    menu.showModal();
    trigger.focus();
  }
  refresh.onclick = load;
  form.querySelector('[data-close]').onclick = close;
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
}
