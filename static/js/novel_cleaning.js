(function (root) {
  'use strict';
  root.mountNovelCleaning = function ({button, key, request, reload}) {
    const make = tag => document.createElement(tag);
    const dialog = make('dialog');
    dialog.className = 'novel-cleaning';
    dialog.setAttribute('aria-labelledby', 'novel-cleaning-title');
    const heading = make('h2');
    heading.id = 'novel-cleaning-title';
    heading.textContent = '清洗已下载正文';
    const content = make('div'); content.className = 'novel-cleaning-content';
    const status = make('p'); status.setAttribute('role', 'status');
    const actions = make('div'); actions.className = 'novel-cleaning-actions';
    function action(parent, title, fn) {
      const b = make('button'); b.textContent = title; b.type = 'button'; b.onclick = fn;
      parent.append(b); return b;
    }
    const cancel = action(actions, '取消', () => { if (!writing) dialog.close(); });
    const confirm = action(actions, '确认清洗', apply);
    dialog.append(heading, content, status, actions); document.body.append(dialog);
    const path = '/api/books/' + encodeURIComponent(key) + '/reclean';
    const line = text => { const p = make('p'); p.textContent = text; content.append(p); };
    let query = '';
    let preview = null, keep = new Set(), offset = 0, seq = 0, writing = false;
    const limit = 25;
    function summary() {
      const rows = preview.candidates;
      const applyCount = rows.filter(r => r.changed && !keep.has(r.id)).length;
      const dirty = rows.some(r => keep.has(r.id) !== r.kept);
      confirm.disabled = Boolean(preview.failed.length) || !(applyCount || dirty);
      confirm.textContent = applyCount ? '确认清洗（' + applyCount + ' 章）' : '保存保留设置';
      status.textContent = '全书已选 ' + applyCount + ' 章清洗，' + keep.size + ' 章保留原文。';
      if (preview.failed.length) status.textContent += '有 ' + preview.failed.length + ' 项读取失败，请重新预览。';
    }
    function showList(focusId) {
      ++seq; content.replaceChildren(); content.scrollTop = 0;
      confirm.hidden = false;
      line('已扫描 ' + preview.scanned + ' 章。勾选「保留原文」后，此章在今后的清洗和阅读版导出中也会保留。');
      for (const sample of preview.samples || []) line('样例：' + sample);
      if (preview.auto_retained_count) line('有 ' + preview.auto_retained_count + ' 章清洗后会变空，已自动保留原文。');
      if (preview.review_count) {
        line('疑似整章推广 ' + preview.review_count + ' 项，仅供审查，不会自动删除。');
      }
      for (const failure of preview.failed.slice(0, 3)) line('第 ' + failure.index + ' 项 · ' + failure.reason);
      const entries = preview.candidates;
      const list = make('div');
      if (entries.length > limit || query) {
        const field = make('input'); field.type = 'search'; field.value = query; field.placeholder = '按章名或目录序号查找';
        field.setAttribute('aria-label', field.placeholder);
        field.oninput = () => { query = field.value; offset = 0; renderEntries(); };
        content.append(field);
      }
      content.append(list);
      function renderEntries() {
        list.replaceChildren();
        const q = query.trim().toLowerCase();
        const filtered = q ? entries.filter(r => (r.name || '').toLowerCase().includes(q) || String(r.index) === q) : entries;
        if (!filtered.length && q) list.textContent = '没有匹配的章节';
        for (const row of filtered.slice(offset, offset + limit)) {
          const section = make('section'); section.className = 'clean-chapter';
          const title = make('strong'); title.textContent = '目录第 ' + row.index + ' 项 · ' + row.name;
          const label = make('label'); const check = make('input'); check.type = 'checkbox';
          check.checked = keep.has(row.id);
          check.onchange = () => { if (check.checked) keep.add(row.id); else keep.delete(row.id); summary(); };
          label.append(check, '保留原文'); section.append(title, label);
          const b = action(section, '查看差异', () => showDiff(row, 0));
          if (row.review_reason) {
            const reason = make('p'); reason.textContent = row.review_reason; section.append(reason);
          }
          list.append(section);
          if (focusId === row.id) b.focus();
        }
        if (offset > 0) action(list, '上一组章节', () => { offset -= limit; renderEntries(); content.scrollTop = 0; });
        if (offset + limit < filtered.length) action(list, '下一组章节', () => { offset += limit; renderEntries(); content.scrollTop = 0; });
      }
      renderEntries();
      summary();
    }
    async function showDiff(row, page) {
      const token = ++seq;
      confirm.hidden = true; content.replaceChildren(); content.scrollTop = 0;
      action(content, '返回章节列表', () => showList(row.id)).focus();
      line(row.name); status.textContent = '正在核对本章原文…';
      try {
        const data = await request(path + '/diff/' + row.id + '?version=' + row.version + '&page=' + page);
        if (!dialog.open || token !== seq) return;
        if (data.error) throw Error(data.error);
        if (!data.change) { status.textContent = '此章当前没有清洗差异。'; return; }
        line('本章生效规则 · ' + data.rules.join('、'));
        line('原文第 ' + data.change.line + ' 行起');
        for (const [label, side] of [['清洗前', 'before'], ['清洗后', 'after']]) {
          const name = make('strong'); name.textContent = label;
          const sample = make('pre');
          const chars = [...data.change[side]];
          const [start, end] = data.change[side + '_range'];
          const highlight = make('mark'); highlight.textContent = chars.slice(start, end).join('');
          if (chars.length) sample.append(chars.slice(0, start).join(''), highlight, chars.slice(end).join(''));
          else sample.textContent = '（空）';
          content.append(name, sample);
        }
        if (page > 0) action(content, '上一处差异', () => showDiff(row, page - 1));
        if (page + 1 < data.total) action(content, '下一处差异', () => showDiff(row, page + 1));
        status.textContent = '差异 ' + (page + 1) + ' / ' + data.total;
      } catch (error) { if (token === seq) status.textContent = '无法读取差异：' + error.message; }
    }
    dialog.addEventListener('cancel', event => { if (writing) event.preventDefault(); });
    dialog.addEventListener('close', () => { ++seq; button.disabled = false; button.focus(); });
    button.onclick = async () => {
      if (dialog.open) return;
      const token = ++seq;
      button.disabled = true; confirm.disabled = true; confirm.hidden = false; cancel.disabled = false;
      content.replaceChildren(); cancel.textContent = '取消'; status.textContent = '正在扫描本地缓存…';
      preview = null; offset = 0; query = ''; dialog.showModal();
      try {
        const data = await request(path + '?dry_run=1', {method:'POST', timeout:120000});
        if (!dialog.open || token !== seq) return;
        if (!data.ok || !data.revision || !Array.isArray(data.candidates)) throw Error(data.error || '预览版本无效');
        preview = data;
        keep = new Set(data.candidates.filter(r => r.kept).map(r => r.id));
        showList();
      } catch (error) { if (token === seq) status.textContent = '预览失败：' + error.message; }
    };
    async function apply() {
      if (writing || confirm.disabled || !preview) return;
      writing = true; confirm.disabled = true; cancel.disabled = true;
      content.replaceChildren(); status.textContent = '正在应用清洗选择…';
      try {
        const data = await request(path, {method:'POST', body:{dry_run:false, revision:preview.revision, keep:[...keep]}, timeout:120000});
        if (data.ok !== true) throw Error(data.error || '清洗失败');
        status.textContent = '已清洗 ' + data.changed + ' 章，保留 ' + data.kept_count + ' 章；' +
          (data.txt_rebuilt ? 'TXT已重建。' : 'TXT未重建。');
        for (const failure of (data.failed || []).slice(0, 3)) line('失败：' + failure.reason);
        try { await reload(); } catch (_) { line('请关闭后刷新详情。'); }
      } catch (error) { status.textContent = '清洗未确认，请重新预览：' + error.message; }
      finally { writing = false; cancel.textContent = '关闭'; cancel.disabled = false; cancel.focus(); }
    }
  };
})(window);
