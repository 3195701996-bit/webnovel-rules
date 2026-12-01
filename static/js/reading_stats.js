(() => {
  const el = id => document.getElementById(id);
  const range = el('range'), tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const today = new Date();
  const localDate = d => [d.getFullYear(), String(d.getMonth()+1).padStart(2,'0'), String(d.getDate()).padStart(2,'0')].join('-');
  range.elements.date.value = localDate(today);
  let sequence = 0;
  function duration(ms) {
    const sec = Math.floor(ms/1000);
    return sec >= 60 ? Math.floor(sec/60) + ' 分 ' + sec%60 + ' 秒' : sec + ' 秒';
  }
  function calendar(days, selected) {
    const host = el('calendar');
    host.replaceChildren();
    let month, grid;
    for (const day of days) {
      if (day.date.slice(0,7) !== month) {
        month = day.date.slice(0,7);
        const block = document.createElement('section'), title = document.createElement('h3');
        title.textContent = month;
        grid = document.createElement('div'); grid.className = 'days';
        for (const name of '一二三四五六日') {
          const label = document.createElement('span'); label.textContent = name; grid.append(label);
        }
        block.append(title, grid); host.append(block);
      }
      const button = document.createElement('button'), ms = day.duration_ms;
      button.textContent = Number(day.date.slice(-2));
      button.dataset.level = ms >= 3600000 ? 4 : ms >= 1800000 ? 3 : ms >= 600000 ? 2 : ms > 0 ? 1 : 0;
      const label = day.date + '，' + duration(ms);
      button.setAttribute('aria-label', label); button.title = label;
      button.style.gridColumn = (new Date(day.date+'T12:00:00Z').getUTCDay()+6)%7+1;
      button.setAttribute('aria-pressed', String(day.date === selected));
      button.onclick = () => {
        host.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed','false');
        button.setAttribute('aria-pressed','true'); el('selected-day').textContent = label;
      };
      if (selected === day.date) el('selected-day').textContent = label;
      grid.append(button);
    }
  }
  async function load() {
    const ticket = ++sequence;
    const selected = range.elements.date.value;
    const query = new URLSearchParams({tz, period:range.elements.period.value, date:selected});
    el('report').hidden = true;
    el('notice').textContent = '正在读取…';
    let warning = '';
    try {
      await ReadingIntervals.sync();
    } catch { warning = '本机阅读区间尚未完成同步。'; }
    try {
      if (sessionStorage.getItem('reading-interval-write-error')) warning += '浏览器曾无法保存阅读区间。';
      const response = await fetch('/api/reading-stats?'+query);
      const data = await response.json();
      if (!response.ok || !data.ok) throw Error(data.error || '无法读取统计');
      if (ticket !== sequence) return;
      el('period-title').textContent = data.start + ' 至 ' + data.end;
      el('total').textContent = '共阅读 ' + duration(data.total_ms);
      el('timezone').textContent = '按 ' + data.tz + ' 的本地日期统计。';
      calendar(data.days, selected);
      el('notice').textContent = warning || (data.total_ms ? '' : '此范围还没有实测阅读时长。');
      el('report').hidden = false;
    } catch (error) {
      if (ticket === sequence) el('notice').textContent = '读取失败，请重新查看。' + error.message;
    }
  }
  range.onsubmit = e => { e.preventDefault(); load(); };
  load();
})();
