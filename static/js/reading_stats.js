(() => {
  const el = id => document.getElementById(id);
  const range = el('range'), tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const today = new Date();
  const localDate = d => [d.getFullYear(), String(d.getMonth()+1).padStart(2,'0'), String(d.getDate()).padStart(2,'0')].join('-');
  range.elements.date.value = localDate(today);
  let sequence = 0, enterGoal = location.hash === '#goal';
  function duration(ms) {
    const sec = Math.floor(ms/1000);
    return sec >= 60 ? Math.floor(sec/60) + ' 分 ' + sec%60 + ' 秒' : sec + ' 秒';
  }
  function calendar(days, selected, period) {
    const host = el('calendar');
    host.replaceChildren();
    let month, grid;
    for (const day of days) {
      if (!grid || (period !== 'week' && day.date.slice(0,7) !== month)) {
        month = day.date.slice(0,7);
        const block = document.createElement('section'), title = document.createElement('h3');
        title.textContent = month;
        grid = document.createElement('div'); grid.className = 'days';
        for (const name of '一二三四五六日') {
          const label = document.createElement('span'); label.textContent = name; grid.append(label);
        }
        if (period !== 'week') block.append(title);
        block.append(grid); host.append(block);
      }
      const button = document.createElement('button'), ms = day.duration_ms;
      button.textContent = Number(day.date.slice(-2));
      button.dataset.level = ms >= 3600000 ? 4 : ms >= 1800000 ? 3 : ms >= 600000 ? 2 : ms > 0 ? 1 : 0;
      const label = day.date + '，' + duration(ms) + (day.achieved ? '，已达标' : '');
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
      const goal = data.goal;
      el('goal-form').elements.minutes.value = goal.minutes;
      el('goal-progress').textContent = '今天已阅读 ' + duration(goal.today_ms) +
        (goal.minutes ? '，目标 ' + goal.minutes + ' 分钟。' : '，尚未设定每日目标。');
      el('streak').textContent = '连续达标 ' + goal.current_streak + ' 天 · 最长 ' + goal.best_streak +
        ' 天 · 累计达标 ' + goal.achieved_days + ' 天';
      calendar(data.days, selected, data.period);
      el('notice').textContent = warning || (data.total_ms ? '' : '此范围还没有实测阅读时长。');
      el('report').hidden = false;
      if (enterGoal) { enterGoal = false; el('goal').focus(); }
    } catch (error) {
      if (ticket === sequence) el('notice').textContent = '读取失败，请重新查看。' + error.message;
    }
  }
  el('goal-form').onsubmit = async event => {
    event.preventDefault();
    const form = event.currentTarget, button = form.querySelector('button');
    const minutes = form.elements.minutes.valueAsNumber;
    button.disabled = true;
    el('goal-notice').textContent = '正在保存…';
    try {
      const response = await fetch('/api/reading-stats/goal', {method:'PUT',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({minutes,tz})});
      const result = await response.json();
      if (!response.ok || result.ok !== true || result.minutes !== minutes) throw Error(result.error || '写入未确认');
      el('goal-notice').textContent = minutes ? '每日目标已保存。' : '已关闭每日目标。';
      await load();
    } catch (error) {
      el('goal-notice').textContent = '保存未确认，请重试。' + error.message;
    } finally {
      button.disabled = false;
      if (document.activeElement === document.body && !el('report').hidden) button.focus();
    }
  };
  range.onsubmit = e => { e.preventDefault(); load(); };
  load();
})();
