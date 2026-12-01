// Subscription settings have their own revision and survive changes to the daily plan.
function bindNovelCalendarSubscription(dialog, base, request) {
  const path = '/daily-plan/calendar-subscription';
  const panel = dialog.querySelector('[data-calendar]');
  const find = selector => panel.querySelector(selector);
  const zone = find('[data-calendar-zone]'), label = find('label'), field = find('input');
  const toggle = find('[data-toggle]'), copy = find('[data-copy]'), retry = find('[data-reload]');
  const status = find('[role=status]');
  let snapshot = null, pendingWrite, ticket = 0;

  function address(pathname) {
    if (typeof pathname !== 'string' || !pathname.startsWith('/') || pathname.startsWith('//')) return null;
    const url = new URL(pathname, location.origin);
    // Accept only this book's feed. Never copy session or query data into an external calendar.
    if (!['http:', 'https:'].includes(url.protocol) || url.origin !== location.origin ||
        url.href !== new URL(base + '/daily-plan/schedule.ics', location.origin).href || url.username || url.password)
      return null;
    return url.href;
  }

  function paint(data, notice) {
    const url = data?.enabled ? address(data.url) : null;
    if (typeof data?.enabled !== 'boolean' || typeof data.revision !== 'string' || !data.revision.trim() ||
        (data.enabled ? (!url || typeof data.timezone !== 'string' || !data.timezone.trim()) : data.url != null))
      throw Error('订阅信息不完整，请重新加载。');
    snapshot = data;
    zone.hidden = label.hidden = copy.hidden = !data.enabled;
    zone.textContent = data.enabled ? '按 ' + data.timezone + ' 时区确定今天的日期。' : '';
    field.value = url || '';
    toggle.hidden = false;
    toggle.textContent = data.enabled ? '停用日历订阅' : '启用日历订阅';
    status.textContent = notice;
  }

  function clear() {
    snapshot = null;
    zone.hidden = label.hidden = toggle.hidden = copy.hidden = retry.hidden = true;
    field.value = '';
    status.textContent = '';
  }

  async function load(command, notice = '') {
    const id = ++ticket;
    const active = () => dialog.open && panel.open && id === ticket;
    clear();
    status.textContent = command ? '正在保存订阅设置…' : '正在读取订阅设置…';
    try {
      let data;
      if (command) {
        pendingWrite = request(path, command);
        try { data = await pendingWrite; } finally { pendingWrite = null; }
      } else {
        if (pendingWrite) await pendingWrite.catch(() => {});
        if (!active()) return;
        data = await request(path);
      }
      if (active()) paint(data, notice);
    } catch (error) {
      if (!active()) return;
      if (command && error.status === 409 && error.code === 'conflict') {
        return load(null, '订阅设置已重新加载，请核对后再操作。');
      }
      status.textContent = error.message;
      retry.hidden = false;
    }
  }

  panel.addEventListener('toggle', () => {
    if (panel.open && dialog.open) load();
    else { ++ticket; clear(); }
  });
  toggle.onclick = () => {
    if (!snapshot || pendingWrite) return;
    const body = {enabled:!snapshot.enabled, revision:snapshot.revision};
    if (body.enabled) {
      body.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (!body.timezone) { status.textContent = '无法读取设备时区，请检查系统设置。'; return; }
    }
    load(body, body.enabled ? '已启用，可复制地址到日历。' : '已停用日历订阅。再次启用时，原订阅地址会恢复可用。');
  };
  retry.onclick = () => load();
  copy.onclick = async () => {
    if (!snapshot?.enabled || !field.value) return;
    const id = ticket;
    field.focus();
    field.select();
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(field.value);
      else if (!document.execCommand('copy')) throw Error('copy');
      if (ticket === id) status.textContent = '已复制订阅地址。';
    } catch {
      if (ticket === id) status.textContent = '地址已选中，请使用系统复制命令。';
    }
  };
  return () => {
    ++ticket;
    panel.open = false;
    clear();
  };
}
