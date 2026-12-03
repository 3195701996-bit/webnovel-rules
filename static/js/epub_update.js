function bindEpubUpdate(key) {
  const dialog = document.getElementById('epub-update');
  const find = selector => dialog.querySelector(selector);
  const picker = find('[data-pick]'), input = find('input'), confirm = find('[data-confirm]');
  const replace = find('[data-replace]'), backup = find('[data-backup]'), close = find('[data-close]');
  const exclusiveWrites = !!window.crypto?.subtle && 'mode' in (window.FileSystemWritableFileStream?.prototype || {});
  const status = find('[role=status]'), diff = find('[data-diff]');
  const endpoint = '/api/books/' + encodeURIComponent(key) + '/epub/update';
  const mime = 'application/epub+zip';
  const hex = /^[0-9a-f]{64}$/;
  const groups = [['added', '新增'], ['revised', '修订'], ['removed', '移除']];
  let options, preview, selection, operation, inputAction;
  let committing = null;
  let nativePicker = typeof window.showOpenFilePicker === 'function';

  function sync() {
    picker.disabled = !!operation;
    confirm.disabled = !!operation || !preview?.changed;
    close.disabled = !!committing;
    backup.hidden = !selection;
    backup.disabled = !!operation;
    replace.hidden = !selection?.writable;
    replace.disabled = !!operation || !preview?.changed;
    if (selection?.copySnapshot) confirm.textContent = '按已核对的预览下载副本';
    else confirm.textContent = selection && !selection.handle ? '重选原件并下载更新副本' : '确认并下载更新副本';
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
    selection = {handle, name:file.name, bytes, writable:exclusiveWrites &&
      typeof handle?.requestPermission === 'function' && typeof handle.createWritable === 'function'};
    preview = result;
    render(result);
    if (!result.changed) status.textContent = '没有需要更新的内容。';
    else if (selection.writable) status.textContent = '可先备份原件，再选择更新原文件或下载副本。';
    else status.textContent = handle ? '此浏览器可下载更新副本。' : '请核对差异。保存时需再选一次原件以核对内容。';
  }
  async function sha256(bytes) {
    const hash = await crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
  }
  async function checkedOriginal(file, source, report, signal) {
    signal.throwIfAborted();
    if (file.size !== source.bytes.byteLength) throw new DOMException('原件与预览时的内容不同。', 'InvalidModificationError');
    const bytes = await file.arrayBuffer();
    signal.throwIfAborted();
    let digest;
    if (window.crypto?.subtle) digest = await sha256(bytes);
    else {
      // LAN HTTP lacks Web Crypto. Hash the freshly selected bytes on the same preview endpoint.
      const response = await post(endpoint + '/preview?' + options, bytes, signal);
      const checked = await response.json();
      checkPreview(checked);
      digest = checked.file_sha256;
      if (digest === report.file_sha256 && checked.revision !== report.revision) {
        throw Object.assign(Error('书库或导出选项已变化，请重新核对。'), {status:409});
      }
    }
    signal.throwIfAborted();
    if (digest !== report.file_sha256) throw new DOMException('原件与预览时的内容不同。', 'InvalidModificationError');
    return bytes;
  }
  async function updatedEdition(bytes, report, signal) {
    const response = await post(endpoint + '?' + options + '&revision=' + report.revision, bytes, signal);
    if (response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase() !== mime ||
        response.headers.get('X-Export-Revision') !== report.revision) throw Error('返回的文件格式或版本与预览不符，请重新核对。');
    const blob = await response.blob();
    signal.throwIfAborted();
    if (!blob.size) throw Error('返回的更新文件为空。');
    return blob;
  }
  function download(blob, name) {
    const link = document.createElement('a');
    link.download = name;
    link.href = URL.createObjectURL(blob);
    document.body.append(link);
    link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  }
  function filename(source, suffix) {
    return source.name.replace(/\.epub$/i, '').slice(0, 160) + suffix + '.epub';
  }
  async function replaceOriginal(source, report, blob, signal) {
    const expected = await sha256(await blob.arrayBuffer());
    signal.throwIfAborted();
    const writer = await source.handle.createWritable({mode:'exclusive'});
    let closed = false, aborting;
    // Cancellation while a native write is pending should release its staging stream too.
    function discard() {
      if (!aborting) aborting = writer.abort().catch(() => {}); // Native failures can already have aborted the stream.
      return aborting;
    }
    signal.addEventListener('abort', discard, {once:true});
    try {
      if (writer.mode !== 'exclusive') {
        source.writable = false;
        throw Error('浏览器未提供独占写入，请下载更新副本。');
      }
      signal.throwIfAborted();
      // Reopen the original, independently of both the preview and the staging file.
      await checkedOriginal(await source.handle.getFile(), source, report, signal);
      await writer.write(blob);
      signal.throwIfAborted();
      await checkedOriginal(await source.handle.getFile(), source, report, signal);
      // Native close publishes the staged bytes. Once it starts, wait for readback.
      committing = signal;
      sync();
      status.textContent = '正在提交并重新打开原文件核验…';
      await writer.close();
      closed = true;
      const saved = await source.handle.getFile();
      if (saved.size !== blob.size || await sha256(await saved.arrayBuffer()) !== expected) {
        throw Error('读回内容与更新成品不同。');
      }
    } catch (error) {
      if (!closed) {
        await discard();
        throw error;
      }
      source.writable = false;
      source.copySnapshot = true;
      throw Error('已提交写入，但读回核验失败。' + error.message + ' 请检查原文件，或按预览下载副本。');
    } finally {
      signal.removeEventListener('abort', discard);
      if (committing === signal) committing = null;
    }
  }
  async function save(source, report, file, inPlace, signal) {
    status.textContent = '正在复核原件并生成更新文件…';
    const bytes = file ? await checkedOriginal(file, source, report, signal) : source.bytes;
    const blob = await updatedEdition(bytes, report, signal);
    if (inPlace) {
      await replaceOriginal(source, report, blob, signal);
      status.textContent = '原文件已更新，重新打开后的 SHA-256 核验通过。可在成品目录中查看修订记录。';
    } else {
      const name = filename(source, '-更新副本');
      download(blob, name);
      status.textContent = '已交给浏览器下载「' + name + '」。可在成品目录中打开修订记录。';
    }
    preview = null;
  }
  async function run(action, suppliedFile) {
    if (!dialog.open || operation || (action !== 'read' && !preview?.changed)) return;
    const source = selection, report = preview, inPlace = action === 'replace';
    if (inPlace && !source?.writable) return;
    const controller = new AbortController(), {signal} = controller;
    operation = controller;
    sync();
    let timer;
    try {
      let handle = action === 'read' ? null : source.handle;
      if (inPlace && await handle.requestPermission({mode:'readwrite'}) !== 'granted') {
        throw new DOMException('未取得写入权限', 'NotAllowedError');
      }
      signal.throwIfAborted();
      const fromSnapshot = action === 'save' && source.copySnapshot;
      if (!suppliedFile && !handle && !fromSnapshot) {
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
      timer = setTimeout(() => { if (committing !== signal) controller.abort(); }, 120000);
      const file = fromSnapshot ? null : (suppliedFile || await handle.getFile());
      signal.throwIfAborted();
      if (action === 'read') await read(file, handle, signal);
      else await save(source, report, file, inPlace, signal);
    } catch (error) {
      if (operation !== controller) return;
      if (inPlace && ['NotAllowedError','SecurityError'].includes(error.name)) {
        status.textContent = '未取得原件写入权限，可以下载更新副本。';
      } else if (inPlace && error.name === 'NoModificationAllowedError') {
        source.copySnapshot = true;
        status.textContent = '原文件正被占用。可以重试，或按已核对的预览下载副本。';
      } else if (inPlace && ['NotFoundError','NotReadableError','InvalidModificationError'].includes(error.name)) {
        source.copySnapshot = true;
        source.writable = false;
        status.textContent = '原件已变化或无法重读，已停止覆盖。可按预览下载副本，之后的外部编辑保留在原件中。';
      } else if (error.name === 'SecurityError' || error.name === 'NotAllowedError') {
        nativePicker = false;
        if (selection) { selection.handle = null; selection.writable = false; }
        status.textContent = '文件访问受限，请再次选择原件。';
      } else if (signal.aborted) status.textContent = '处理超时，请重试。';
      else if (error.name === 'AbortError') status.textContent = inPlace ? '原文件更新已中止。' : '已取消选择。';
      else {
        if ([400,409,413].includes(error.status) || error.name === 'InvalidModificationError') preview = null;
        status.textContent = error.message;
      }
    } finally {
      clearTimeout(timer);
      if (operation === controller) { operation = null; sync(); }
    }
  }
  backup.onclick = () => {
    if (!selection || operation) return;
    download(new Blob([selection.bytes], {type:mime}), filename(selection, '-原件备份'));
    status.textContent = '已交给浏览器下载预览时的原件备份。';
  };
  replace.onclick = () => run('replace');
  picker.onclick = () => run('read');
  confirm.onclick = () => run('save');
  input.onchange = () => {
    const action = inputAction;
    inputAction = null;
    if (action && input.files[0]) run(action, input.files[0]);
  };
  input.oncancel = () => { inputAction = null; status.textContent = '已取消选择。'; };
  close.onclick = () => { reset(); dialog.close(); };
  dialog.addEventListener('cancel', event => {
    if (committing) event.preventDefault();
    else reset();
  });
  dialog.addEventListener('close', () => { if (!dialog.open) reset(); });
  return query => {
    reset();
    options = query;
    const params = new URLSearchParams(query);
    find('[data-options]').textContent = [params.get('clean') === '1' ? '去除广告' : '保留广告',
      params.get('omit_promotions') === '1' ? '排除推广页' : '保留推广页',
      params.get('keep_missing') === '1' ? '原位保留缺章' : '跳过缺章',
      params.get('vertical') === '1' ? '竖排' : '横排'].join(' · ');
    dialog.showModal();
  };
}
