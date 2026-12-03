function mountReserveBudget(panel, path) {
  const form = panel.querySelector('form');
  const fields = ['first','last','limit_bytes','reserve_bytes'];
  const start = panel.querySelector('[data-start]');
  const status = panel.querySelector('[role=status]');
  let preview, generation = 0, running = false, timer;

  function invalidate() {
    ++generation;
    clearTimeout(timer);
    preview = null;
    start.disabled = true;
    status.textContent = '';
  }
  function display(r) {
    const b = n => n.toLocaleString('zh-CN') + ' 字节';
    const range = r.continuous ? r.first_name + ' 至 ' + r.through : '尚无完整话';
    const available = Math.max(0, Math.min(form.elements.limit_bytes.valueAsNumber - r.occupied_bytes,
      r.free_bytes - form.elements.reserve_bytes.valueAsNumber));
    return [r.first_name + ' 至 ' + r.last_name, '已占 ' + b(r.occupied_bytes),
      '已知待取约 ' + b(r.known_missing_bytes), '体积未知 ' + r.unknown_pages + ' 页、另有 ' + r.unknown_chapters + ' 话页数待查',
      '磁盘可用 ' + b(r.free_bytes), '可再存 ' + b(available), '连续可读 ' + r.continuous + ' 话（' + range + '）',
      '本次已接收 ' + b(r.transferred_bytes), r.reason || ({queued:'已排队', running:'正在备读', done:'备读完成'}[r.state] || '')].filter(Boolean).join('。');
  }
  async function load(initial = false, submit = false) {
    if (!panel.open || (submit && (!preview || running))) return;
    const current = ++generation;
    clearTimeout(timer);
    const values = Object.fromEntries(fields.map(k => [k, form.elements[k].valueAsNumber]));
    const body = submit ? {...values, revision:preview.revision} : undefined;
    const query = initial || submit ? '' : '?' + new URLSearchParams({first:values.first, last:values.last});
    start.disabled = true;
    for (const el of form.elements) el.disabled = true;
    try {
      const r = await mangaReserveRequest(path + query, body);
      if (current !== generation) return;
      if (initial) for (const k of fields) form.elements[k].value = r[k];
      preview = r;
      running = ['queued','running'].includes(r.state);
      status.textContent = display(r);
      if (running) timer = setTimeout(() => load(), 600);
    } catch (error) {
      if (current !== generation) return;
      preview = null;
      running = false;
      status.textContent = error.message;
    } finally {
      if (current === generation) {
        for (const el of form.elements) el.disabled = running;
        start.disabled = running || !preview || !form.checkValidity();
      }
    }
  }
  form.oninput = invalidate;
  form.onsubmit = e => { e.preventDefault(); if (form.reportValidity()) void load(); };
  start.onclick = () => { if (form.reportValidity()) void load(false, true); };
  panel.ontoggle = () => {
    invalidate();
    running = false;
    if (panel.open) void load(true);
  };
}
