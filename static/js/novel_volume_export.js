'use strict';

function bindNovelVolumeExport(key, request) {
  const dialog = document.querySelector('#novel-volume-export');
  const find = selector => dialog.querySelector(selector);
  const volumes = find('[data-volumes]'), results = find('[data-report]'), status = find('[role=status]');
  const preview = find('[data-preview]'), save = find('[data-save]'), refresh = find('[data-refresh]');
  const base = '/api/books/' + encodeURIComponent(key) + '/volume-export';
  const checked = name => [...dialog.querySelectorAll('input[name=' + name + ']:checked')].map(i => i.value);
  let catalog, report, controller, attachment;

  function reset() {
    controller?.abort();
    attachment?.remove();
    attachment = null;
    report = null;
    results.replaceChildren();
    save.disabled = true;
    const formats = checked('formats');
    find('[name=vertical]').disabled = !formats.includes('epub');
    preview.disabled = !catalog || !checked('volumes').length || !formats.length;
  }
  function settings() {
    const formats = checked('formats');
    return {catalog, volumes:checked('volumes'), formats, clean:find('[name=clean]').checked,
      omit_promotions:find('[name=omit]').checked, keep_missing:find('[name=keep_missing]').checked,
      vertical:formats.includes('epub') && find('[name=vertical]').checked};
  }
  async function load() {
    catalog = null;
    reset();
    volumes.replaceChildren();
    find('[data-all-row]').hidden = true;
    refresh.hidden = true;
    status.textContent = '正在读取本地卷册…';
    controller = new AbortController();
    const {signal} = controller;
    try {
      const data = await request(base, {signal, cache:'no-store'});
      if (signal.aborted) return;
      catalog = data.catalog;
      find('[data-all-row]').hidden = data.volumes.length < 2;
      find('[data-all]').checked = find('[data-all]').indeterminate = false;
      for (const scope of data.volumes) {
        const label = document.createElement('label'), input = document.createElement('input');
        input.type = 'checkbox'; input.name = 'volumes'; input.value = scope.id;
        input.checked = data.volumes.length === 1;
        const range = scope.start + '–' + (scope.start + scope.chapters.length - 1);
        label.append(input, scope.label + ' · 目录第 ' + range + ' 项');
        const details = document.createElement('details'), summary = document.createElement('summary');
        summary.textContent = '查看 ' + scope.chapters.length + ' 个目录项';
        details.append(summary);
        details.ontoggle = () => {
          if (!details.open || details.querySelector('ol')) return;
          const list = document.createElement('ol'); list.start = scope.start;
          for (const name of scope.chapters) {
            const li = document.createElement('li'); li.textContent = name; list.append(li);
          }
          details.append(list);
        };
        volumes.append(label, details);
      }
      reset();
      status.textContent = data.volumes.length ? '' : '目录中没有章节。';
    } catch (error) {
      if (!signal.aborted) { status.textContent = error.message; refresh.hidden = false; }
    }
  }
  dialog.onchange = event => {
    // Loading the catalog is independent of edits to format or cleaning options.
    if (!catalog) return;
    const all = find('[data-all]'), inputs = [...volumes.querySelectorAll('input')];
    if (event.target === all) inputs.forEach(input => { input.checked = all.checked; });
    const count = checked('volumes').length;
    all.checked = count > 0 && count === inputs.length;
    all.indeterminate = count > 0 && count < inputs.length;
    reset();
    status.textContent = '请核对当前选择。';
  };
  function describe(files) {
    const file = files[0];
    const details = document.createElement('details'), summary = document.createElement('summary');
    summary.textContent = file.label + ' · ' + files.map(f => f.format.toUpperCase()).join('、') + ' · ' + file.exported_count +
      ' 章，缺 ' + file.missing.length + '，排除 ' + file.omitted.length +
      (file.placeholder_count ? '，含 ' + file.placeholder_count + ' 个缺章占位' : '');
    details.append(summary);
    const lines = [['缺正文', file.missing], ['排除推广', file.omitted], ['保留原文', file.auto_retained]];
    const add = text => { const p = document.createElement('p'); p.textContent = text; details.append(p); };
    for (const output of files) {
      add(output.name);
      if (output.format === 'epub') {
        add((output.has_cover ? '含封面' : output.cover_notice) + ' · 正文插图 ' + output.illustration_count + ' 处');
        if (output.unavailable_image_count) add('另有 ' + output.unavailable_image_count + ' 处插图仅保留文字说明');
      }
    }
    for (const [label, rows] of lines)
      for (const row of rows) add(label + ' · 原目录第 ' + row.source_index + ' 项 · ' + row.name);
    if (file.kept_count) add('按单章设置保留原文 ' + file.kept_count + ' 章');
    results.append(details);
  }
  preview.onclick = async () => {
    reset();
    const selected = settings();
    controller = new AbortController();
    const {signal} = controller;
    preview.disabled = true;
    status.textContent = '正在核对所选卷的本地正文…';
    try {
      const data = await request(base + '/preview', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify(selected), signal, timeout:120000});
      if (signal.aborted) return;
      const groups = new Map();
      for (const file of data.files) {
        const key = JSON.stringify([file.volume, file.exported_count, file.missing, file.omitted, file.auto_retained, file.kept_count]);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(file);
      }
      for (const group of groups.values()) describe(group);
      report = {...selected, revision:data.revision};
      refresh.hidden = true;
      save.disabled = !data.ready;
      status.textContent = !data.ready ? '有卷没有可导出的正文，请调整选择。' :
        (data.files.some(f => f.missing.length) ? '部分导出，缺失章节见各文件明细。' : '') +
        '确认后下载 ' + data.files.length + ' 个文件，合装为一个 ZIP。';
      results.scrollIntoView({block:'nearest'});
    } catch (error) {
      if (!signal.aborted) { status.textContent = error.message; refresh.hidden = error.status !== 409; }
    } finally {
      if (!signal.aborted) preview.disabled = false;
    }
  };
  save.onclick = () => {
    if (!report || save.disabled) return;
    attachment?.remove();
    const frame = document.createElement('iframe');
    frame.name = 'novel-volume-attachment'; frame.hidden = true;
    frame.setAttribute('sandbox', 'allow-same-origin allow-downloads');
    attachment = frame;
    frame.onload = () => {
      if (attachment !== frame) return;
      let message = '浏览器未收到组合包，请重新核对。';
      try {
        const doc = frame.contentDocument;
        if (doc?.URL === 'about:blank') return;
        message = JSON.parse(doc.body.textContent).error || message;
      } catch { /* A failed navigation can hide its response. */ }
      reset(); refresh.hidden = false; status.textContent = message;
    };
    dialog.append(frame);
    const form = document.createElement('form'), input = document.createElement('input');
    form.method = 'post'; form.action = base; form.target = frame.name;
    input.type = 'hidden'; input.name = 'selection'; input.value = JSON.stringify(report);
    form.append(input); dialog.append(form); form.submit(); form.remove();
    save.disabled = true;
    status.textContent = '正在生成组合包，下载开始后可在浏览器下载列表查看。';
  };
  refresh.onclick = load;
  find('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { catalog = null; reset(); });
  return options => {
    for (const input of dialog.querySelectorAll('[name=formats]')) input.checked = input.value === options.format;
    find('[name=clean]').checked = options.clean; find('[name=omit]').checked = options.omit;
    find('[name=keep_missing]').checked = !!options.keepMissing;
    find('[name=vertical]').checked = options.vertical;
    dialog.showModal();
    load();
  };
}
