function bindEpubUpdate(key) {
  const dialog = document.getElementById('epub-update');
  const find = selector => dialog.querySelector(selector);
  const picker = find('[data-pick]'), input = find('input'), confirm = find('[data-confirm]');
  const status = find('[role=status]'), diff = find('[data-diff]');
  const endpoint = '/api/books/' + encodeURIComponent(key) + '/epub/update';
  const mime = 'application/epub+zip';
  const hex = /^[0-9a-f]{64}$/;
  const groups = [['added', '新增'], ['revised', '修订'], ['removed', '移除']];
  let options, preview, selection, operation, inputAction;
  let nativePicker = typeof window.showOpenFilePicker === 'function';

  function sync() {
    picker.disabled = !!operation;
    confirm.disabled = !!operation || !preview?.changed;
    confirm.textContent = selection && !selection.handle ? '重选原件并下载更新副本' : '确认并下载更新副本';
  }
  function clearPreview() {
    preview = selection = null;
    find('[data-file]').textContent = '';
    diff.replaceChildren();
  }
  function reset() {
    operation?.abort();
    operation = inputAction = null;
    clearPreview();
    input.value = '';
    status.textContent = '';
    sync();
  }
  function checkSize(file) {
    if (!file.size) throw Error('所选文件为空。');
    if (file.size > 128 * 1024 * 1024) throw Error('原件超过 128 MiB。');
  }
  async function post(path, bytes, signal) {
    const response = await fetch(path, {method:'POST', headers:{'Content-Type':mime}, body:bytes, signal});
    if (response.ok) return response;
    const error = await response.json().catch(() => null);
    const message = error?.error || ({400:'无法识别这个 EPUB', 409:'原件或书库版本已变化，请重新核对',
      413:'原件超过 128 MiB'})[response.status] || response.statusText;
    const failure = Error('HTTP ' + response.status + ' · ' + message);
    failure.status = response.status;
    throw failure;
  }
  function render(result) {
    diff.replaceChildren();
    for (const [key, label] of groups) {
      const rows = result[key];
      if (!rows.length) {
        const line = document.createElement('p');
        line.textContent = label + ' 0 章';
        diff.append(line);
        continue;
      }
      const section = document.createElement('details'), title = document.createElement('summary');
      title.textContent = label + ' ' + rows.length + ' 章';
      const list = document.createElement('ul'), more = document.createElement('button');
      more.type = 'button'; more.className = 'op-btn'; more.textContent = '显示更多' + label + '章节';
      let count = 0;
      function showRows() {
        for (const row of rows.slice(count, count + 40)) {
          const item = document.createElement('li');
          item.textContent = (key === 'removed' ? '原目录' : '新目录') + '第 ' + row.index + ' 章 · ' + row.name;
          list.append(item);
        }
        count = list.children.length;
        more.hidden = count >= rows.length;
      }
      more.onclick = showRows;
      section.open = rows.length <= 12;
      section.append(title, list, more);
      showRows();
      diff.append(section);
    }
    const order = document.createElement('p'), history = document.createElement('p');
    order.textContent = '章节顺序' + (result.reordered ? '有调整' : '一致') + ' · ' +
      (result.metadata_changed ? '作品资料或导出设置有变更' : '作品资料及导出设置一致');
    history.textContent = '原件已有 ' + result.history_count + ' 条修订记录。';
    diff.append(order, history);
  }
  function checkPreview(result) {
    const rowsValid = groups.every(([key]) => Array.isArray(result?.[key]) &&
      result[key].every(row => typeof row?.name === 'string' && Number.isSafeInteger(row.index) && row.index >= 1));
    if (!rowsValid || result.ok !== true || !hex.test(result.revision) || !hex.test(result.file_sha256) ||
        !Number.isSafeInteger(result.history_count) || result.history_count < 0 ||
        ['changed','reordered','metadata_changed'].some(field => typeof result[field] !== 'boolean')) {
      throw Error('更新预览不完整，请重新核对。');
    }
  }
  async function read(file, handle, signal) {
    clearPreview();
    find('[data-file]').textContent = '所选原件 · ' + file.name;
    checkSize(file);
    status.textContent = '正在核对原件和本书目录…';
    const bytes = await file.arrayBuffer();
    signal.throwIfAborted();
    const response = await post(endpoint + '/preview?' + options, bytes, signal);
    const result = await response.json();
    signal.throwIfAborted();
    checkPreview(result);
    selection = {handle, name:file.name, size:file.size};
    preview = result;
    render(result);
    status.textContent = !result.changed ? '没有需要更新的内容。' : handle ?
      '请核对差异。确认后会重新读取原件。' : '请核对差异。保存时需再选一次原件以核对内容。';
  }
  async function save(file, signal) {
    const report = preview;
    const changed = () => {
      preview = null;
      throw Error('原件与预览时的内容不同，请重新选择并核对。');
    };
    if (file.size !== selection.size) changed();
    status.textContent = '正在复核原件并生成更新副本…';
    const bytes = await file.arrayBuffer();
    signal.throwIfAborted();
    let digest;
    if (window.crypto?.subtle) {
      const hash = await crypto.subtle.digest('SHA-256', bytes);
      digest = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
    } else {
      // LAN HTTP lacks Web Crypto. Ask the same preview endpoint to hash the freshly read bytes.
      const response = await post(endpoint + '/preview?' + options, bytes, signal);
      const checked = await response.json();
      checkPreview(checked);
      digest = checked.file_sha256;
      if (digest === report.file_sha256 && checked.revision !== report.revision) {
        preview = null;
        throw Error('书库或导出选项已变化，请重新核对。');
      }
    }
    signal.throwIfAborted();
    if (digest !== report.file_sha256) changed();
    const response = await post(endpoint + '?' + options + '&revision=' + report.revision, bytes, signal);
    if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime ||
        response.headers.get('X-Export-Revision') !== report.revision) throw Error('返回的文件格式或版本与预览不符，请重新核对。');
    const blob = await response.blob();
    signal.throwIfAborted();
    if (!blob.size) throw Error('返回的更新文件为空。');
    const link = document.createElement('a');
    link.download = selection.name.replace(/\.epub$/i, '').slice(0, 160) + '-更新副本.epub';
    link.href = URL.createObjectURL(blob);
    document.body.append(link);
    link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    preview = null;
    status.textContent = '已交给浏览器下载「' + link.download + '」。可在成品目录中打开修订记录。';
  }
  async function run(action, suppliedFile) {
    if (!dialog.open || operation || (action === 'save' && !preview?.changed)) return;
    const controller = new AbortController(), {signal} = controller;
    operation = controller;
    sync();
    let timer;
    try {
      let handle = action === 'save' ? selection.handle : null;
      if (!suppliedFile && !handle) {
        if (!nativePicker || action === 'save') {
          inputAction = action;
          input.value = '';
          input.click();
          return;
        }
        [handle] = await window.showOpenFilePicker({multiple:false,
          types:[{description:'EPUB 电子书', accept:{[mime]:['.epub']}}]});
      }
      signal.throwIfAborted();
      timer = setTimeout(() => controller.abort(new DOMException('处理超时，请重试。', 'TimeoutError')), 120000);
      const file = suppliedFile || await handle.getFile();
      signal.throwIfAborted();
      if (action === 'read') await read(file, handle, signal);
      else await save(file, signal);
    } catch (error) {
      if (operation !== controller) return;
      if (error.name === 'SecurityError' || error.name === 'NotAllowedError') {
        nativePicker = false;
        if (selection) selection.handle = null;
        status.textContent = '文件访问受限，请再次选择原件。';
      } else if (signal.aborted) status.textContent = '处理超时，请重试。';
      else if (error.name === 'AbortError') status.textContent = '已取消选择。';
      else {
        if ([400,409,413].includes(error.status)) preview = null;
        status.textContent = error.message;
      }
    } finally {
      clearTimeout(timer);
      if (operation === controller) { operation = null; sync(); }
    }
  }
  picker.onclick = () => run('read');
  confirm.onclick = () => run('save');
  input.onchange = () => {
    const action = inputAction;
    inputAction = null;
    if (action && input.files[0]) run(action, input.files[0]);
  };
  input.oncancel = () => { inputAction = null; status.textContent = '已取消选择。'; };
  find('[data-close]').onclick = () => { reset(); dialog.close(); };
  dialog.addEventListener('cancel', reset);
  dialog.addEventListener('close', () => { if (!dialog.open) reset(); });
  return query => {
    reset();
    options = query;
    const params = new URLSearchParams(query);
    find('[data-options]').textContent = [params.get('clean') === '1' ? '去除广告' : '保留广告',
      params.get('omit_promotions') === '1' ? '排除推广页' : '保留推广页',
      params.get('vertical') === '1' ? '竖排' : '横排'].join(' · ');
    dialog.showModal();
  };
}
