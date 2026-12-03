(() => {
  const el = id => document.getElementById(id);
  let points = [], busy = false, chosen = '', ready = false;
  let generation = 0, refreshing = false;
  const message = text => { el('message').textContent = text; };
  async function json(url, method = 'GET', body) {
    const response = await fetch(url, {method, cache:'no-store',
      headers:body ? {'Content-Type':'application/json'} : {}, body:body ? JSON.stringify(body) : undefined});
    let result;
    try { result = await response.json(); } catch {}
    if (!response.ok || !result?.ok) throw Error(result?.error || '无法读取恢复点，请刷新记录');
    return result;
  }
  const contents = point => Object.entries(point.inventory).map(([name, count]) => name + ' ' + count + ' 个文件').join('、');
  function selected() { return points.find(p => p.id === el('points').value); }
  function controls() {
    const point = selected();
    el('fields').disabled = !ready || busy;
    el('points').disabled = busy || !points.length;
    el('refresh').disabled = busy;
    el('create').disabled = busy || !ready;
    el('restore').disabled = busy || !point;
    el('download').hidden = !point;
    if (point) el('download').href = '/api/backups/' + encodeURIComponent(point.id) + '/file';
    el('inventory').textContent = point ? contents(point) + '（ZIP ' + point.bytes.toLocaleString() + ' 字节）' : '';
  }
  function render(state, config) {
    if (config) {
      el('enabled').checked = state.config.enabled;
      el('time').value = state.config.time;
      el('keep').value = state.config.keep;
      el('zone').textContent = '引擎时区 ' + state.zone;
    }
    const old = el('points').value;
    points = state.points;
    el('points').replaceChildren(new Option(points.length ? '请选择' : '暂无恢复点', ''));
    for (const point of points) el('points').add(new Option(point.created + ' · ' + point.id.slice(0, 8), point.id));
    if (points.some(p => p.id === old)) el('points').value = old;
    const last = state.last_success, fail = state.last_failure;
    el('success').textContent = '最近成功：' + (last ? last.created + '，' + contents(last) : '暂无');
    el('failure').textContent = '最近失败：' + (fail ? fail.at + '，' + fail.reason : '暂无');
    el('pending').textContent = state.pending ? state.pending + ' 开始备份' : '';
    ready = true;
    controls();
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    generation++;
    controls();
    try { await action(); }
    catch (error) {
      message(error.message);
      try { render(await json('/api/backups'), !ready); } catch {}
    } finally { busy = false; controls(); }
  }
  el('config').onsubmit = event => {
    event.preventDefault();
    run(async () => {
      const config = {enabled:el('enabled').checked, time:el('time').value, keep:Number(el('keep').value)};
      render(await json('/api/backups/config', 'PUT', config), true);
      message('计划已保存');
    });
  };
  el('refresh').onclick = () => run(async () => {
    render(await json('/api/backups'), !ready);
    message('记录已刷新');
  });
  el('create').onclick = () => run(async () => {
    message('正在生成并校验备份…');
    render(await json('/api/backups', 'POST'), false);
    message('备份已保存');
  });
  el('points').onchange = controls;
  let reviewId = 0, revision = '';
  function line(parent, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
  }
  el('confirm').addEventListener('close', () => { reviewId++; revision = ''; });
  el('restore').onclick = async () => {
    const point = selected();
    if (!point) return;
    const attempt = ++reviewId;
    chosen = point.id;
    revision = '';
    el('apply').disabled = el('trial').disabled = true;
    el('summary').textContent = point.created + ' · ' + point.id.slice(0, 8) + '，' + contents(point);
    el('review').textContent = '正在对照本机记录…';
    el('trial-result').replaceChildren();
    el('confirm').showModal();
    try {
      const report = await json('/api/backups/' + encodeURIComponent(point.id) + '/preview');
      if (attempt !== reviewId || !el('confirm').open) return;
      const groups = new Map();
      for (const row of report.rows) {
        if (!groups.has(row.action)) groups.set(row.action, []);
        groups.get(row.action).push(row);
      }
      el('review').replaceChildren();
      for (const [action, rows] of groups) {
        const section = line(el('review'), 'details', '');
        line(section, 'summary', action + ' · ' + rows.length);
        let shown = 0;
        const more = document.createElement('button');
        more.className = 'btn';
        more.textContent = '查看更多记录';
        function showMore() {
          more.remove();
          for (const row of rows.slice(shown, shown + 50)) {
            const details = [row.category, row.path, row.record,
              row.before && '本机：' + row.before, row.after && '备份：' + row.after];
            line(section, 'p', details.filter(Boolean).join(' · '));
          }
          shown += 50;
          if (shown < rows.length) section.append(more);
        }
        more.onclick = showMore;
        section.ontoggle = () => { if (section.open && !shown) showMore(); };
      }
      line(el('review'), 'p', report.excluded);
      revision = report.revision;
      el('apply').disabled = el('trial').disabled = false;
    } catch (error) { if (attempt === reviewId) el('review').textContent = error.message; }
  };
  el('trial').onclick = async () => {
    const attempt = reviewId;
    el('trial').disabled = el('apply').disabled = true;
    el('trial-result').textContent = '正在隔离库试恢复…';
    try {
      const result = await json('/api/backups/' + encodeURIComponent(chosen) + '/trial', 'POST', {revision});
      if (attempt !== reviewId || !el('confirm').open) return;
      el('trial-result').textContent = '隔离库已读回 · ' + result.restored + ' 个文件';
      for (const record of result.records) line(el('trial-result'), 'p', record);
      el('apply').disabled = el('trial').disabled = false;
    } catch (error) { if (attempt === reviewId) el('trial-result').textContent = error.message; }
  };
  el('cancel').onclick = () => el('confirm').close();
  el('apply').onclick = () => {
    const id = chosen, reviewed = revision;
    if (!reviewed) return;
    el('confirm').close();
    run(async () => {
      message('正在校验并恢复…');
      const result = await json('/api/backups/' + encodeURIComponent(id) + '/restore', 'POST', {confirm:id, revision:reviewed});
      message('已恢复 ' + result.restored + ' 个文件');
    });
  };
  async function refreshRecords() {
    if (!ready || busy || refreshing || document.hidden || el('confirm').open ||
        document.activeElement === el('points')) return;
    const current = generation;
    refreshing = true;
    try {
      const state = await json('/api/backups');
      if (current === generation && !el('confirm').open && document.activeElement !== el('points')) {
        render(state, false);
      }
    } catch {
      // Keep the last known records; explicit refresh reports connection errors.
    } finally { refreshing = false; }
  }
  document.addEventListener('visibilitychange', refreshRecords);
  setInterval(refreshRecords, 15000);
  run(async () => render(await json('/api/backups'), true));
})();
