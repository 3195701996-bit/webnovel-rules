// A portable draft belongs to exactly one text revision and the original recording.
function audioAlignmentReview({model, track, audio, generate, apply, undo, report, run, startPreview}) {
  const node = id => document.getElementById(id);
  const pageSize = 20;
  let draft = null, previewEnd = null, epoch = 0, group = 0;
  function stopPreview() {
    if (previewEnd !== null) audio.pause();
    previewEnd = null;
  }
  audio.addEventListener('timeupdate', () => {
    if (previewEnd !== null && audio.currentTime >= previewEnd) stopPreview();
  });
  function clear() {
    stopPreview(); epoch++;
    draft = null;
    node('draft-review').hidden = true;
    node('draft-rows').replaceChildren();
    node('draft-file').value = '';
    node('draft-undo').hidden = !model()?.can_undo_draft;
    if (node('draft-to')) {
      node('draft-from').value = 0;
      node('draft-to').value = Math.min(track()?.duration_ms || 0, 1800000) / 1000;
    }
  }
  function bind(data) {
    const page = model(), selected = track();
    if (!selected || data?.format !== 'reader-audio-draft-v1' || data.edition !== page.edition ||
        data.revision !== page.revision || data.chapter_url !== page.chapter_url || data.track_id !== selected.id ||
        !Array.isArray(data.rows) || data.rows.length !== page.paragraphs.length)
      throw Error('草稿与当前版本、章节或音轨不符。');
    const rows = data.rows.map((r, i) => {
      const original = page.paragraphs[i];
      if (r?.paragraph !== original.paragraph || r.text !== original.text || typeof r.reason !== 'string' ||
          r.reason.length > 200) throw Error('草稿段落与原文不符。');
      const {start_ms:start, end_ms:end} = r;
      const empty = start == null && end == null;
      if (!empty && (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 ||
          end <= start || end > selected.duration_ms)) throw Error('草稿的起止时刻无效。');
      const decision = r.decision ?? (!r.reason && !empty ? 'include' : 'review');
      if (!['review','include','skip'].includes(decision)) throw Error('草稿的核对状态无效。');
      return {...original, start_ms:start ?? null, end_ms:end ?? null, reason:r.reason, decision};
    });
    stopPreview(); group = 0; draft = {format:data.format, edition:page.edition, revision:page.revision,
      chapter_url:page.chapter_url, track_id:selected.id, rows}; render();
  }
  function summary() {
    const pending = draft.rows.filter(r => r.decision === 'review').length;
    const included = draft.rows.filter(r => r.decision === 'include').length;
    node('draft-summary').textContent = included + ' 段待配对 · ' + pending + ' 段待核对';
    node('draft-apply').disabled = pending > 0 || !included;
  }
  function render() {
    const list = node('draft-rows');
    list.replaceChildren();
    const start = group * pageSize, stop = Math.min(start + pageSize, draft.rows.length);
    node('draft-nav').hidden = draft.rows.length <= pageSize;
    node('draft-prev').disabled = !group;
    node('draft-next').disabled = stop === draft.rows.length;
    node('draft-range').textContent = (start + 1) + '–' + stop + ' / ' + draft.rows.length;
    for (const row of draft.rows.slice(start, stop)) {
      const li = document.createElement('li'); li.value = row.paragraph + 1;
      const text = document.createElement('p'); text.textContent = row.text;
      const reason = document.createElement('small'); reason.textContent = row.reason || '词句已对上';
      const range = document.createElement('div'); range.className = 'times';
      for (const [key, name] of [['start_ms','起点'],['end_ms','终点']]) {
        const label = document.createElement('label'); label.textContent = name + '（毫秒）';
        const input = document.createElement('input'); input.type = 'number'; input.min = '0'; input.step = '1';
        input.value = row[key] ?? ''; input.setAttribute('aria-label', '第 ' + li.value + ' 段' + name);
        input.oninput = () => { row[key] = Number.isInteger(input.valueAsNumber) ? input.valueAsNumber : null; };
        label.append(input); range.append(label);
      }
      const listen = document.createElement('button'); listen.type = 'button'; listen.textContent = '试听本段';
      listen.onclick = () => run(async () => {
        const current = segment(row);
        stopPreview(); startPreview(); audio.currentTime = current.start_ms / 1000;
        previewEnd = current.end_ms / 1000;
        try { await audio.play(); } catch (error) { stopPreview(); throw error; }
      });
      const decision = document.createElement('select'); decision.setAttribute('aria-label','第 ' + li.value + ' 段核对结果');
      for (const [value, title] of [['review','待核对'],['include','选入配对'],['skip','跳过本段']])
        decision.add(new Option(title,value));
      decision.value = row.decision; decision.onchange = () => {row.decision = decision.value; summary();};
      li.append(text, reason, range, listen, decision); list.append(li);
    }
    const previous = model().pair;
    node('draft-apply').textContent = previous && previous.track_id !== track().id ? '确认换轨并配对' : '确认配对';
    node('draft-review').hidden = false; summary();
  }
  function segment(row) {
    if (!Number.isInteger(row.start_ms) || !Number.isInteger(row.end_ms) || row.start_ms < 0 ||
        row.start_ms >= row.end_ms || row.end_ms > track().duration_ms)
      throw Error('请核对第 ' + (row.paragraph + 1) + ' 段起止时刻。');
    return {paragraph:row.paragraph, text:row.text, start_ms:row.start_ms, end_ms:row.end_ms};
  }
  node('draft-prev').onclick = () => { if (group > 0) { stopPreview(); group--; render(); } };
  node('draft-next').onclick = () => { if ((group + 1) * pageSize < draft.rows.length) { stopPreview(); group++; render(); } };
  const generateButton = node('draft-generate');
  if (generateButton) generateButton.onclick = () => run(async () => {
    if (!track()) throw Error('请先选择一条本地音轨。');
    const turn = epoch;
    const start = node('draft-from').valueAsNumber, end = node('draft-to').valueAsNumber;
    if (!Number.isFinite(start) || !Number.isFinite(end)) throw Error('请填写录音的起止秒数。');
    generateButton.disabled = true; report('正在本机分析所选录音…');
    try {
      const data = await generate(Math.round(start * 1000), Math.round(end * 1000));
      if (epoch === turn) { bind(data); report('草稿已生成，请试听待核对的段落。'); }
    } finally { generateButton.disabled = false; }
  });
  node('draft-file').onchange = () => run(async () => {
    const turn = epoch, file = node('draft-file').files[0];
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) throw Error('请选择 2 MiB 以内的对齐草稿。');
    const data = JSON.parse((await file.text()).replace(/^\uFEFF/, ''));
    if (turn === epoch) { bind(data); report('已打开草稿，确认后才会保存配对。'); }
  });
  node('draft-export').onclick = () => {
    if (!draft) return;
    const link = document.createElement('a'), file = new Blob([JSON.stringify(draft)], {type:'application/json'});
    link.href = URL.createObjectURL(file); link.download = '录音对齐草稿.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  node('draft-apply').onclick = () => run(async () => {
    if (!draft || draft.rows.some(r => r.decision === 'review')) throw Error('请先核对标记的段落。');
    const rows = draft.rows.filter(r => r.decision === 'include').map(segment);
    if (!rows.length) throw Error('请至少选入一段录音。');
    await apply(rows);
  });
  node('draft-discard').onclick = () => { clear(); report('已放弃草稿。'); };
  node('draft-undo').onclick = () => run(undo);
  return {clear, stopPreview, previewing: () => previewEnd !== null};
}
