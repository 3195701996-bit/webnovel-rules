(() => {
  const view = document.querySelector('#activity'), days = document.querySelector('#days');
  const status = document.querySelector('#status'), more = document.querySelector('#load'), order = document.querySelector('#order');
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const clock = new Intl.DateTimeFormat('zh-CN', {timeZone:tz, hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'});
  let cursor = null, generation = 0, lastDay, list;
  const ids = new Set();
  async function load(reset, sync = true) {
    const number = ++generation;
    if (reset) {
      cursor = null; lastDay = null; days.replaceChildren(); ids.clear();
    }
    more.disabled = true;
    status.textContent = '正在读取本书活动…';
    const params = new URLSearchParams({...view.dataset, tz, order:order.value});
    if (cursor) params.set('cursor', cursor);
    // Offline sessions may accumulate over many works. Render the indexed book
    // query immediately; refresh the first page once if pending evidence arrives.
    const delivery = sync ? BookActivity.sync().catch(() => -1) : Promise.resolve(0);
    try {
      let warning = '';
      try { if (sessionStorage.getItem('book-activity:storage-error')) warning += '浏览器曾无法保存阅读会话。'; } catch {}
      const res = await fetch('/api/book-activity?' + params, {cache:'no-store'});
      if (!res.ok) throw Error('读取阅读活动失败');
      const data = await res.json();
      if (number !== generation) return;
      document.querySelector('#edition').textContent = data.title ? data.title + ' · 作品版本' : '作品版本';
      for (const row of data.events) {
        if (ids.has(row.id)) continue;
        ids.add(row.id);
        if (lastDay !== row.day) {
          const heading = document.createElement('h2'); heading.textContent = lastDay = row.day;
          list = document.createElement('ol'); days.append(heading, list);
        }
        const item = document.createElement('li'), time = document.createElement('time');
        time.dateTime = new Date(row.at_ms).toISOString(); time.textContent = clock.format(row.at_ms);
        item.dataset.type = row.type; item.append(time, row.label + (row.detail ? ' · ' + row.detail : '')); list.append(item);
      }
      cursor = data.next_cursor; more.hidden = !cursor; more.textContent = '加载更多';
      status.textContent = warning + (data.empty_reason === 'no_dated_evidence' ? '本书暂无可核实日期的活动。' : '') +
        '按 ' + tz + ' 分日。旧记录仅显示已保存时间的活动。';
      delivery.then(count => {
        if (number !== generation) return;
        if (count < 0) status.textContent += ' 本机还有尚未同步的阅读会话。';
        else if (count && reset) load(true, false);
      });
    } catch {
      if (number !== generation) return;
      status.textContent = '暂时无法读取本书活动，请检查本机服务后重试。'; more.hidden = false; more.textContent = '重试';
    } finally { if (number === generation) more.disabled = false; }
  }
  order.onchange = () => load(true);
  more.onclick = () => load(false);
  load(true);
})();
