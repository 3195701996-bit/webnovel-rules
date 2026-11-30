'use strict';

function mountNovelTxtChapters(key) {
  const button = $('#txt-chapters-btn');
  const dialog = $('#txt-chapters-dialog');
  const kind = $('#txt-chapters-kind');
  const pattern = $('#txt-chapters-pattern');
  const preview = $('#txt-chapters-preview');
  const apply = $('#txt-chapters-apply');
  const cancel = $('#txt-chapters-cancel');
  const list = $('#txt-chapters-list');
  const status = $('#txt-chapters-status');
  const path = '/api/books/' + encodeURIComponent(key) + '/txt-chapters/';
  let savedRule, pending, reviewed;
  let applying = false;

  function resetPreview() {
    pending?.abort();
    pending = null;
    reviewed = null;
    apply.disabled = true;
    preview.disabled = kind.value === 'custom' && !pattern.value.trim();
    list.replaceChildren();
    list.hidden = true;
    $('#txt-chapters-custom').hidden = kind.value !== 'custom';
    status.textContent = preview.disabled ? '请输入标题匹配表达式。' : '请预览新规则，核对章节后再应用。';
  }

  async function showPreview() {
    resetPreview();
    if (preview.disabled) return;
    const rule = kind.value === 'custom' ? {kind: 'custom', pattern: pattern.value} : {kind: 'default'};
    const controller = new AbortController();
    pending = controller;
    preview.disabled = true;
    status.textContent = '正在从导入原文件预览分章…';
    try {
      const data = await requestJSON(path + 'preview', {
        method: 'POST', body: {rule}, signal: controller.signal, timeout: 120000,
      });
      if (controller.signal.aborted || !dialog.open) return;
      if (data.ok !== true || typeof data.revision !== 'string' || !data.revision ||
          !Number.isInteger(data.count) || data.count < 0 || !Array.isArray(data.chapters)) {
        throw Error(data.error || '分章预览不完整');
      }
      const rows = data.chapters.slice(0, 100);
      for (const chapter of rows) {
        const item = document.createElement('li');
        const heading = document.createElement('strong');
        heading.textContent = chapter.name;
        const line = document.createElement('small');
        line.textContent = '第 ' + chapter.line + ' 行';
        const excerpt = document.createElement('p');
        excerpt.textContent = chapter.excerpt;
        item.append(heading, line, excerpt);
        list.append(item);
      }
      list.hidden = !rows.length;
      status.textContent = '共 ' + data.count + ' 章' +
        (data.truncated || rows.length < data.count ? '，预览前 ' + rows.length + ' 章。' : '。');
      if (rows.length && data.count > 0) {
        reviewed = {rule, revision: data.revision};
        apply.disabled = false;
      }
    } catch (error) {
      if (!controller.signal.aborted && dialog.open) status.textContent = '预览失败，请重试。' + error.message;
    } finally {
      if (pending === controller) {
        pending = null;
        preview.disabled = false;
      }
    }
  }

  apply.onclick = async () => {
    if (!reviewed || applying) return;
    applying = true;
    kind.disabled = pattern.disabled = preview.disabled = apply.disabled = cancel.disabled = true;
    status.textContent = '正在应用分章…';
    try {
      const data = await requestJSON(path + 'apply', {method: 'POST', body: reviewed, timeout: 120000});
      if (data.ok !== true) throw Error(data.error || '应用失败');
      location.reload();
    } catch (error) {
      applying = false;
      kind.disabled = pattern.disabled = cancel.disabled = false;
      resetPreview();
      status.textContent = (error.status === 409 ? '书籍已更改。' : '应用未确认。') +
        '请重新预览后再应用。' + error.message;
      preview.focus();
    }
  };
  kind.onchange = pattern.oninput = resetPreview;
  preview.onclick = showPreview;
  cancel.onclick = () => dialog.close();
  dialog.addEventListener('cancel', event => { if (applying) event.preventDefault(); });
  dialog.addEventListener('close', () => { if (!dialog.open) resetPreview(); });
  button.onclick = () => {
    kind.value = savedRule?.kind === 'custom' ? 'custom' : 'default';
    pattern.value = kind.value === 'custom' ? savedRule.pattern : '';
    dialog.showModal();
    showPreview();
  };
  return detail => {
    button.hidden = !(detail.local_import && detail.original_format === 'txt');
    savedRule = detail.txt_chapter_rule;
  };
}
