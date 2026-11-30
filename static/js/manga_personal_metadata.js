// The editable record contains overrides only. Empty text remains empty on the wire.
function mountMangaPersonalMetadata({button, dialog, path, getDetail, getOriginalCover}) {
  const form = dialog.querySelector('form');
  const fields = form.querySelector('fieldset');
  const {title, description, cover_file: fileInput} = form.elements;
  const preview = form.querySelector('img');
  const coverState = form.querySelector('.metadata-cover-state');
  const status = form.querySelector('[role=status]');
  const clearCover = form.querySelector('[data-clear-cover]');
  const reset = form.querySelector('[data-reset]');
  const retry = form.querySelector('[data-reload]');
  const cancel = form.querySelector('[data-cancel]');
  const save = form.querySelector('[type=submit]');
  let saved = null;
  let removeCover = false;
  let objectUrl = '';
  let loading = null;
  let saving = false;

  function message(text, error = false) {
    status.classList.toggle('error', error);
    status.textContent = text;
  }

  function releasePreview() {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = '';
  }

  function showCover() {
    releasePreview();
    const file = fileInput.files[0];
    if (file) objectUrl = URL.createObjectURL(file);
    const url = objectUrl || (removeCover ? '' : saved.cover || getOriginalCover());
    preview.hidden = !url;
    if (url) preview.src = url;
    else preview.removeAttribute('src');
    clearCover.hidden = !file && (!saved.cover || removeCover);
    if (file) coverState.textContent = '保存后使用新封面';
    else if (removeCover) coverState.textContent = '保存后使用原封面';
    else coverState.textContent = saved.cover ? '当前使用自定义封面' : '当前沿用原封面';
  }

  function useOriginalCover() {
    fileInput.value = '';
    removeCover = Boolean(saved.cover);
    showCover();
  }

  async function readSaved() {
    const controller = new AbortController();
    loading = controller;
    fields.disabled = true;
    save.disabled = true;
    retry.hidden = true;
    message('正在读取个人资料…');
    try {
      const record = await requestJSON(path, {signal: controller.signal});
      if (controller.signal.aborted) return;
      if (!Number.isSafeInteger(record.revision) || record.revision < 0 ||
          ['title', 'description', 'cover'].some(key => typeof record[key] !== 'string') ||
          (record.cover && new URL(record.cover, location.href).origin !== location.origin)) {
        throw new Error('个人资料响应格式异常');
      }
      saved = record;
      const detail = getDetail();
      title.value = record.title;
      description.value = record.description;
      title.placeholder = detail.original_title || (!record.title && detail.title) || '沿用原始显示名';
      const sourceDescription = detail.original_description ?? (!record.description && detail.description);
      description.placeholder = sourceDescription || detail.intro || '沿用原始简介';
      fileInput.value = '';
      removeCover = false;
      showCover();
      fields.disabled = false;
      save.disabled = false;
      message('');
      title.focus();
    } catch (error) {
      if (controller.signal.aborted) return;
      message('读取失败：' + error.message, true);
      retry.hidden = false;
    } finally {
      if (loading === controller) loading = null;
    }
  }

  button.addEventListener('click', () => {
    if (dialog.open) return;
    form.reset();
    saved = null;
    preview.hidden = true;
    preview.removeAttribute('src');
    clearCover.hidden = true;
    coverState.textContent = '';
    retry.textContent = '重新读取';
    dialog.showModal();
    readSaved();
  });
  cancel.onclick = () => dialog.close();
  dialog.addEventListener('cancel', event => {
    if (saving) event.preventDefault();
  });
  dialog.addEventListener('close', () => {
    loading?.abort();
    releasePreview();
    form.reset();
    button.focus({preventScroll:true});
  });
  fileInput.onchange = () => {
    if (fileInput.files.length) removeCover = false;
    showCover();
  };
  preview.onerror = () => { preview.hidden = true; };
  clearCover.onclick = useOriginalCover;
  reset.onclick = () => {
    title.value = '';
    description.value = '';
    useOriginalCover();
    message('保存后恢复原始显示名、简介和封面。');
  };
  retry.onclick = readSaved;

  form.onsubmit = async event => {
    event.preventDefault();
    if (!saved || save.disabled || saving) return;
    const body = new FormData();
    body.set('revision', String(saved.revision));
    body.set('title', title.value);
    body.set('description', description.value);
    const file = fileInput.files[0];
    if (file) body.set('cover_file', file);
    else if (removeCover) body.set('remove_cover', '1');
    saving = true;
    fields.disabled = cancel.disabled = save.disabled = true;
    message('正在保存…');
    try {
      const response = await fetch(path, {method:'POST', body, signal:AbortSignal.timeout(30000)});
      const result = response.status === 204 ? {} : await response.json().catch(() => null);
      if (!response.ok || !result || result.ok === false || result.error) {
        if (response.status === 409) {
          retry.textContent = '放弃草稿并读取最新资料';
          retry.hidden = false;
        }
        const reason = result?.error || (response.ok ? '无法确认保存结果' : response.statusText);
        const prefix = response.status === 409 ? '版本冲突' : '保存失败';
        throw new Error(prefix + '（HTTP ' + response.status + '）：' + reason);
      }
      // Re-read this same catalog so clearing an override uses the current source data.
      location.reload();
    } catch (error) {
      const reason = error.name === 'TimeoutError' || error instanceof TypeError
        ? '保存结果尚未确认，请重新打开编辑器核对。' : error.message;
      message(reason, true);
      fields.disabled = cancel.disabled = false;
      save.disabled = !retry.hidden;
      saving = false;
    }
  };
}
