(() => {
  const panel = document.getElementById('background-operations');
  const rows = panel.querySelector('[data-jobs]');
  const message = panel.querySelector('[role=status]');
  const labels = {running: '进行中', completed: '已完成', failed: '有失败'};
  let timer, loading = false, previous = null;

  function render(jobs) {
    const fragment = document.createDocumentFragment();
    for (const job of jobs) {
      const item = document.createElement('li');
      const heading = document.createElement('strong');
      heading.textContent = job.label + ' · ' + labels[job.state];
      const step = document.createElement('div');
      step.textContent = [job.step, ...job.current].join(' · ');
      item.append(heading, step);
      if (job.total !== null) {
        const count = document.createElement('div');
        count.textContent = '已处理 ' + job.done + ' / ' + job.total + ' ' + job.unit;
        if (job.failed) count.textContent += ' · ' + job.failed + ' 部失败';
        item.append(count);
      }
      fragment.append(item);
    }
    rows.replaceChildren(fragment);
  }

  async function refresh() {
    clearTimeout(timer);
    if (loading || document.hidden || !panel.open) return;
    loading = true;
    let delay = 5000;
    try {
      const response = await fetch('/api/background-operations', {cache: 'no-store'});
      if (!response.ok) throw new Error();
      const {operations} = await response.json();
      const signature = JSON.stringify(operations);
      if (signature !== previous) {
        render(operations);
        previous = signature;
      }
      const active = operations.filter(job => job.state === 'running').length;
      const summary = operations.length ? '进行中 ' + active + ' 项' : '暂无后台任务';
      if (message.textContent !== summary) message.textContent = summary;
      if (active) delay = 1000;
    } catch {
      message.textContent = '暂时无法读取后台进度，稍后自动重试';
    } finally {
      loading = false;
      if (panel.open && !document.hidden) timer = setTimeout(refresh, delay);
    }
  }
  panel.addEventListener('toggle', refresh);
  document.addEventListener('visibilitychange', refresh);
  window.addEventListener('pageshow', refresh);
  refresh();
})();
