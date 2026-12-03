(function (root) {
  'use strict';
  root.mountReaderExport = function ({button, key, request, name, openUpdate, openVolumes}) {
    const dialog = document.createElement('dialog'); dialog.className = 'novel-cleaning reader-edition';
    const title = document.createElement('h2'); title.id = 'reader-export-title'; title.textContent = '导出电子书';
    dialog.setAttribute('aria-labelledby', title.id);
    const note = document.createElement('p'); note.textContent = '连续章节编号、标准标题；只生成导出副本，不修改缓存、原始TXT或阅读记录。';
    const controls = document.createElement('div');
    function option(text, checked, parent = controls) {
      const label = document.createElement('label'); label.className = 'novel-recovery-row';
      const input = document.createElement('input'); input.type = 'checkbox'; input.checked = checked;
      const span = document.createElement('span'); span.textContent = text; label.append(input, span); parent.append(label); return input;
    }
    const clean = option('去除正文中的已知广告', true);
    const omit = option('排除明确推广独立页（仅影响本次导出）', false);
    const keepMissing = option('在目录原位保留缺章，并注明原因', false);
    const formatLabel = document.createElement('label'); formatLabel.textContent = '文件格式 ';
    const format = document.createElement('select');
    for (const [value, label] of [['txt', 'TXT 纯文本'], ['epub', 'EPUB 电子书（含章节目录）']]) {
      const item = document.createElement('option'); item.value = value; item.textContent = label; format.append(item);
    }
    format.value = 'txt'; formatLabel.append(format); controls.append(formatLabel);
    const epubOptions = document.createElement('div');
    controls.append(epubOptions);
    const vertical = option('竖排阅读（从右向左翻页）', false, epubOptions);
    const content = document.createElement('div'); content.className = 'novel-cleaning-content';
    const status = document.createElement('p'); status.setAttribute('role', 'status');
    const actions = document.createElement('div'); actions.className = 'novel-cleaning-actions';
    function makeButton(text) { const b = document.createElement('button'); b.type = 'button'; b.textContent = text; return b; }
    const close = makeButton('取消'), preview = makeButton('生成预览'), save = makeButton('保存阅读版');
    actions.append(close, preview, save); dialog.append(title, note, controls, content, status, actions); document.body.append(dialog);
    const update = makeButton('更新已有 EPUB');
    update.className = 'op-btn'; update.setAttribute('aria-haspopup', 'dialog');
    epubOptions.append(update);
    update.onclick = () => openUpdate(options());
    const volumes = makeButton('按卷与格式导出');
    volumes.setAttribute('aria-haspopup', 'dialog'); volumes.className = 'op-btn';
    controls.append(volumes);
    volumes.onclick = () => openVolumes({format:format.value, clean:clean.checked, omit:omit.checked, keepMissing:keepMissing.checked, vertical:vertical.checked});
    const mail = makeButton('发送到阅读器');
    controls.append(mail);
    mail.onclick = () => {
      root.location.assign('/reader-mail/' + encodeURIComponent(key) + '?format=' + format.value + '&' + options());
    };
    const base = () => '/api/books/' + encodeURIComponent(key) + '/' + format.value;
    let busy = false, report = null, inspection = null, failedCheck = false;
    const options = () => `clean=${clean.checked ? 1 : 0}&omit_promotions=${omit.checked ? 1 : 0}` +
      (keepMissing.checked ? '&keep_missing=1' : '') +
      (format.value === 'epub' ? `&vertical=${vertical.checked ? 1 : 0}` : '');
    const line = text => { const p = document.createElement('p'); p.textContent = text; content.append(p); };
    function sync() {
      epubOptions.hidden = format.value !== 'epub';
      for (const b of [button, close, preview, clean, omit, keepMissing, format, vertical]) b.disabled = busy;
      mail.disabled = volumes.disabled = update.disabled = busy || !!inspection;
      preview.disabled = busy || !!inspection;
      save.disabled = busy || !!inspection || failedCheck || !report;
    }
    function resetCheck() {
      inspection?.abort();
      inspection = null;
      failedCheck = false;
    }
    function appendChapterLink(item, row) {
      if (Number.isInteger(row.source_index) && row.source_index > 0 && row.chapter_url) {
        const link = document.createElement('a'); link.className = 'reader-edition-chapter';
        link.href = '/reader/' + encodeURIComponent(key) + '?ch=' + row.source_index +
          '&chapter_url=' + encodeURIComponent(row.chapter_url);
        link.textContent = `打开原目录第${row.source_index}项 · ${row.name}`;
        item.append(' ', link);
      }
    }
    function showCheck(data) {
      const check = makeButton('检查 EPUB 成品');
      const results = document.createElement('div'); results.className = 'reader-edition-results';
      content.append(check, results);
      check.onclick = async () => {
        if (busy || inspection || report !== data) return;
        const controller = new AbortController();
        inspection = controller;
        check.disabled = true;
        results.replaceChildren();
        status.textContent = '正在生成 EPUB 并检查目录、章节和插图…';
        sync();
        try {
          const result = await request(base() + '/check?' + options() + '&revision=' + data.revision,
            {method: 'POST', timeout: 120000, signal: controller.signal});
          if (inspection !== controller) return;
          if (result.ok !== true || result.revision !== data.revision ||
              result.chapter_count !== data.exported_count || !Array.isArray(result.issues) ||
              !Array.isArray(result.chapters) || result.passed !== (result.issues.length === 0) ||
              (result.passed && result.chapters.length !== result.chapter_count)) throw new Error('检查报告与预览不符');
          const rows = result.passed ? result.chapters : result.issues;
          failedCheck = !result.passed;
          status.textContent = result.passed ? `结构检查通过，共 ${rows.length} 章。` : `结构检查发现 ${rows.length} 项问题。`;
          function appendRows(container, entries) {
            let offset = 0;
            function more() {
              for (const row of entries.slice(offset, offset + 20)) {
                const item = document.createElement('p');
                item.textContent = row.message || row.heading;
                appendChapterLink(item, row);
                container.append(item);
              }
              offset += 20;
              if (offset < entries.length) {
                const next = makeButton('显示更多检查结果');
                next.onclick = () => { next.remove(); more(); };
                container.append(next);
              }
            }
            more();
          }
          const audit = result.accessibility;
          if (audit && Array.isArray(audit.warnings) && Array.isArray(audit.review)) {
            const scope = document.createElement('p');
            const coverage = audit.documents_checked < audit.documents_expected ?
              '部分文档无法读取。' : '';
            scope.textContent = !audit.documents_checked ? '未能检查插图说明，请先检查 EPUB 结构。' : coverage + '插图文字说明：' + audit.warnings.length + ' 项告警，' + audit.review.length + ' 项待人工核对。';
            results.append(scope);
            for (const [label, entries] of [['查看告警', audit.warnings], ['核对说明与原图', audit.review]]) {
              if (!entries.length) continue;
              const group = document.createElement('details');
              const summary = document.createElement('summary');
              summary.textContent = label + '（' + entries.length + '）';
              group.append(summary);
              appendRows(group, entries);
              results.append(group);
            }
          }
          appendRows(results, rows);
        } catch (error) {
          if (inspection !== controller) return;
          if (error.status === 409 || error.status === 400) { report = null; content.replaceChildren(); }
          if (error.data?.issue) appendChapterLink(content, error.data.issue);
          status.textContent = '成品检查失败：' + error.message;
        } finally {
          if (inspection === controller) { inspection = null; check.disabled = false; sync(); }
        }
      };
    }
    function invalidate() { resetCheck(); report = null; content.replaceChildren(); status.textContent = '选项已变化，请重新预览。'; sync(); }
    clean.onchange = omit.onchange = keepMissing.onchange = vertical.onchange = format.onchange = invalidate;
    button.onclick = () => {
      if (busy || dialog.open) return;
      resetCheck(); report = null; content.replaceChildren(); status.textContent = '先核对预览，再保存文件。'; sync(); dialog.showModal(); close.focus();
    };
    close.onclick = () => { if (!busy) { resetCheck(); dialog.close(); } };
    dialog.addEventListener('close', () => button.focus());
    dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); else resetCheck(); });
    preview.onclick = async () => {
      if (busy || inspection) return;
      resetCheck(); busy = true; report = null; content.replaceChildren(); status.textContent = '正在生成本地预览…'; sync();
      try {
        const data = await request(base() + '/preview?' + options(), {timeout: 120000});
        if ((format.value === 'epub' && data.vertical !== vertical.checked) ||
            data.ok !== true || data.clean !== clean.checked || data.omit_promotions !== omit.checked ||
            typeof data.revision !== 'string' || !/^[0-9a-f]{64}$/.test(data.revision)) throw new Error('预览版本或选项无效');
        for (const [count, rows] of [['exported_count', 'chapters'], ['omitted_count', 'omitted'], ['missing_count', 'missing']]) {
          if (!Number.isInteger(data[count]) || data[count] < 0 || !Array.isArray(data[rows]) || data[rows].length !== data[count]) throw new Error('预览数量不一致');
        }
        if (keepMissing.checked && (data.keep_missing !== true || data.placeholder_count !== data.missing_count ||
            data.available_count + data.placeholder_count !== data.exported_count)) throw new Error('缺章占位与目录数量不符');
        if (!(data.available_count ?? data.exported_count)) throw new Error('没有可导出的本地正文');
        report = data;
        if (format.value === 'epub') showCheck(data);
        if (data.auto_retained?.length) {
          line(`有 ${data.auto_retained.length} 章清洗后会变空，已纳入原文。`);
          for (const item of data.auto_retained.slice(0, 20)) line(`保留目录第${item.source_index}项：${item.name}`);
        }
        if (format.value === 'epub' && Number.isInteger(data.illustration_count)) {
          line(`${data.has_cover ? '含原书封面' : data.cover_notice} · 正文插图 ${data.illustration_count} 处 · 图像文件 ${data.image_file_count} 个`);
        }
        if (format.value === 'epub' && data.can_fetch_cover === true) {
          const fetchCover = makeButton('下载书源封面');
          fetchCover.onclick = async () => {
            if (busy || inspection) return;
            busy = true; fetchCover.disabled = true; sync();
            status.textContent = '正在下载书源封面…';
            try {
              await request(base() + '/cover', {method:'POST',timeout:35000});
            } catch (error) {
              status.textContent = '下载封面失败：' + error.message;
              return;
            } finally {
              busy = false; fetchCover.disabled = false; sync();
            }
            await preview.onclick();
          };
          content.append(fetchCover);
        }
        if (data.unavailable_image_count > 0) line(`另有 ${data.unavailable_image_count} 处插图仅保留文字说明。`);
        if (data.kept_count) line(`按保留设置纳入原文 ${data.kept_count} 章`);
        line(`导出 ${data.exported_count} 章 · 排除 ${data.omitted_count} 项 · 本地缺失 ${data.missing_count} 章`);
        if (data.placeholder_count) line(`目录中有 ${data.placeholder_count} 个缺章占位，补下载后可重新导出。`);
        else if (data.missing_count) line('本次导出将跳过缺失章节。');
        for (const item of data.omitted.slice(0, 100)) line(`排除目录第${item.source_index}项：${item.name}`);
        for (const item of data.chapters.slice(0, 20)) line(`${item.heading}（原目录第${item.source_index}项）`);
        line('最多展示100个排除项及20个标题；上述计数包含全部章节。');
        status.textContent = '预览已就绪；正文或选项变化时需重新预览。';
      } catch (error) {
        report = null;
        if (error.data?.issue) appendChapterLink(content, error.data.issue);
        status.textContent = '预览失败：' + error.message;
      }
      finally { busy = false; sync(); }
    };
    save.onclick = async () => {
      if (busy || inspection || failedCheck || !report) return;
      const path = `${base()}?layout=reader&${options()}&revision=${report.revision}`;
      const mime = format.value === 'epub' ? 'application/epub+zip' : 'text/plain';
      const filename = (String(name() || 'book').replace(/[\\/:*?"<>|\r\n\x00]/g, '_').trim().slice(0, 80) || 'book') + '-阅读版.' + format.value;
      busy = true; sync(); status.textContent = '正在保存阅读版…';
      let timer;
      try {
        // 支持文件系统API时直接流式写入；不支持时使用浏览器Blob下载。
        const handle = typeof root.showSaveFilePicker === 'function' ? await root.showSaveFilePicker({suggestedName: filename,
          types: [{description: format.value.toUpperCase(), accept: {[mime]: ['.' + format.value]}}]}) : null;
        const controller = new AbortController(); timer = setTimeout(() => controller.abort(), 120000);
        const response = await root.fetch(path, {signal: controller.signal});
        if (!response.ok) {
          if (response.status === 409) { report = null; content.replaceChildren(); }
          let message = `HTTP ${response.status}`;
          try { message += ' · ' + (await response.json()).error; } catch (_) {}
          throw new Error(message);
        }
        if ((response.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase() !== mime) throw new Error('文件格式与预览不符，请重新导出');
        if (handle) {
          if (!response.body) throw new Error('没有可读取的正文流');
          await response.body.pipeTo(await handle.createWritable());
          status.textContent = '阅读版已保存。';
        } else {
          const blob = await response.blob(); const url = URL.createObjectURL(blob);
          const link = document.createElement('a'); link.href = url; link.download = filename;
          document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 60000);
          status.textContent = '已交给浏览器下载，请在下载列表确认完成。';
        }
      } catch (error) { status.textContent = error.name === 'AbortError' ? '保存已取消或超时，原缓存不受影响。' : '保存失败：' + error.message; }
      finally { if (timer) clearTimeout(timer); busy = false; sync(); }
    };
    sync();
  };
})(window);
