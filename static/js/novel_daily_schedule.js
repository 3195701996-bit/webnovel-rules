// A page is a server snapshot. Reading an anchor and marking a row are separate actions.
function bindNovelDailySchedule({base, localDay, validDate, validAnchor, request, write, waitForWrite,
  beginJump, readBoundary, back}) {
  const endpoint = '/daily-plan/schedule';
  const dialog = document.querySelector('#novel-daily-schedule');
  const find = selector => dialog.querySelector(selector);
  const body = find('.schedule-body'), footer = find('footer'), list = find('ol');
  const planStatus = find('[data-plan-status]'), status = find('[role=status]'), retry = find('[data-retry]');
  const adjust = find('[data-adjust]'), form = find('form'), date = find('input');
  const prev = find('[data-prev]'), next = find('[data-next]'), template = find('template');
  const resetCalendar = bindNovelCalendarSubscription(dialog, base, request);
  const labels = {active:'进行中', paused:'已暂停', done:'已完成'};
  let snapshot = null, day, generation = 0;
  const {resetDay, changedDay} = watchDailyPlanDay(dialog, localDay, () => refresh(snapshot?.page));

  function valid(data) {
    const n = (value, min, max = Number.MAX_SAFE_INTEGER) =>
      Number.isSafeInteger(value) && value >= min && value <= max;
    if (!data || !Object.hasOwn(labels, data.status) ||
        typeof data.revision !== 'string' || !data.revision.trim() || !n(data.total, 1) ||
        !n(data.read_count, 0, data.total) || !n(data.due_count, 0, data.total - data.read_count) ||
        data.pages !== Math.ceil(data.total / 20) || !n(data.page, 1, data.pages)) return false;
    const done = data.status === 'done';
    if (done !== (data.read_count === data.total) ||
        !(done ? data.first_unread === null : n(data.first_unread, 1, data.read_count + 1)) ||
        !(data.next_on === null || (!done && validDate(data.next_on)))) return false;
    const offset = (data.page - 1) * 20;
    return Array.isArray(data.items) && data.items.length === Math.min(20, data.total - offset) &&
      data.items.every((row, i) => row?.number === offset + i + 1 && n(row.chars, 1) &&
        (row.due_on === null || validDate(row.due_on)) && typeof row.read === 'boolean' &&
        (row.read || (data.first_unread !== null && row.number >= data.first_unread)) &&
        (row.number !== data.first_unread || (!row.read && row.due_on === data.next_on)) &&
        row.available === (row.read || (data.status === 'active' && row.due_on !== null && row.due_on <= day)));
  }

  function paint(data, message) {
    snapshot = data;
    planStatus.hidden = body.hidden = footer.hidden = false;
    planStatus.textContent = labels[data.status];
    find('[data-due]').textContent = data.due_count + ' 段';
    find('[data-read]').textContent = data.read_count + ' / ' + data.total;
    find('[data-first]').textContent = data.first_unread === null ? '全书已读完，可选择已读段回读。'
      : '首个未读：第 ' + data.first_unread + ' 段 · ' + (data.next_on || '待排期');
    adjust.hidden = data.status !== 'active';
    if (adjust.hidden) adjust.open = false;
    date.min = day;
    if (!validDate(date.value) || date.value < day) date.value = day;

    const rows = document.createDocumentFragment();
    for (const item of data.items) {
      const row = template.content.firstElementChild.cloneNode(true);
      row.value = item.number;
      const number = row.querySelector('[data-number]');
      number.textContent = '第 ' + item.number + ' 段';
      number.id = 'schedule-number-' + item.number;
      for (const action of row.querySelectorAll('button')) action.setAttribute('aria-describedby', number.id);
      row.querySelector('[data-date]').textContent = item.due_on || (item.read ? '日期未记录' : '待排期');
      row.querySelector('[data-chars]').textContent = item.chars + ' 字';
      const state = row.querySelector('[data-state]');
      state.textContent = item.read ? '已读' : item.available ? '到期可读' : data.status === 'paused' ? '已暂停' : '未到期';
      if (!item.read && item.available) state.dataset.state = 'due';
      row.querySelector('.schedule-actions').hidden = !item.available;
      row.querySelector('[data-mark]').hidden = item.read;
      if (item.read) row.querySelector('[data-side=start]').textContent = '重读起点';
      rows.append(row);
    }
    list.start = data.items[0].number;
    list.replaceChildren(rows);
    prev.disabled = data.page === 1;
    next.disabled = data.page === data.pages;
    find('[data-page]').textContent = '第 ' + data.page + ' / ' + data.pages + ' 页';
    status.textContent = message;
  }

  function clear() {
    snapshot = null;
    planStatus.hidden = body.hidden = footer.hidden = true;
    list.replaceChildren();
  }

  async function run(operation, message, refreshOnConflict = true) {
    const ticket = ++generation;
    const current = () => dialog.open && ticket === generation;
    const active = () => current() && !changedDay();
    body.inert = footer.inert = true;
    retry.hidden = true;
    status.textContent = message;
    let focusAfter;
    try {
      focusAfter = await operation(active);
    } catch (error) {
      if (!active()) return;
      if (error.status === 409 && error.code === 'edition_changed' &&
          typeof error.revision === 'string' && error.revision.trim()) {
        dialog.close();
        back(error.revision);
        return;
      }
      if (refreshOnConflict && error.status === 409 && ['locked', 'conflict', 'edition_changed', 'anchor_changed'].includes(error.code)) {
        refresh(snapshot?.page, error.message || '日程已更新，请重新选择。');
        return;
      }
      clear();
      status.textContent = error.code === 'edition_changed' ? '原书正文已变化，请返回计划核对版本。' : error.message;
      retry.hidden = false;
    } finally {
      if (current()) {
        body.inert = footer.inert = false;
        if (focusAfter && [dialog, document.body].includes(document.activeElement))
          focusAfter.focus({preventScroll:true});
      }
    }
  }

  function checkPage(data, page) {
    if (!valid(data) || data.page !== (page ? Math.min(page, data.pages) : Math.ceil((data.first_unread ?? 1) / 20)))
      throw Error('日程数据不完整，请重新加载。');
  }

  function refresh(page, notice = '') {
    if (!dialog.open) return;
    const previousPage = snapshot?.page;
    day = resetDay();
    run(async active => {
      await waitForWrite();
      if (!active()) return;
      const query = new URLSearchParams({day});
      if (page) query.set('page', page);
      const data = await request(endpoint + '?' + query);
      if (!active()) return;
      checkPage(data, page);
      if (data.portion !== null) throw Error('日程返回了意外的分段，请重新加载。');
      paint(data, notice);
      if (data.page !== previousPage) {
        body.scrollTop = 0;
        if (previousPage) {
          const continuing = data.page > previousPage ? next : prev;
          return continuing.disabled ? (next.disabled ? prev : next) : continuing;
        }
      }
    }, '正在读取日程…', false);
  }

  function canAct() {
    return dialog.open && snapshot && !body.inert && !changedDay();
  }

  function mutate(action, fields) {
    if (!canAct()) return;
    const payload = {action, ...fields, revision:snapshot.revision, day, page:snapshot.page};
    run(async active => {
      const data = await write(endpoint, payload);
      if (!active()) return;
      checkPage(data, payload.page);
      paint(data, action === 'rewind' ? '已更新未读段的日期。' : '第 ' + fields.number + ' 段已标为已读。');
      if (action === 'rewind') {
        adjust.open = false;
        return adjust.querySelector('summary');
      }
      return list.querySelector('li[value="' + fields.number + '"] [data-side=start]');
    }, '正在保存日程…');
  }

  function openBoundary(item, side) {
    const pending = beginJump();
    const {revision, page} = snapshot;
    run(async active => {
      const query = new URLSearchParams({day, page, number:item.number, revision});
      const data = await request(endpoint + '?' + query);
      if (!active()) return;
      if (data?.revision !== revision)
        throw Object.assign(Error('日程已更新，请重新选择。'), {status:409, code:'conflict'});
      const part = data.portion;
      checkPage(data, page);
      const checked = data.items.find(row => row.number === item.number);
      if (!checked?.available || checked.read !== item.read || checked.due_on !== item.due_on || checked.chars !== item.chars ||
          part?.number !== item.number || part.chars !== item.chars || !validAnchor(part.start) || !validAnchor(part.end))
        throw Error('无法核对本段位置，请重新加载日程。');
      if (pending()) await readBoundary(part[side], () => active() && pending(), dialog);
      if (active()) status.textContent = '';
    }, '正在核对原文位置…');
  }

  list.onclick = event => {
    const button = event.target.closest('button');
    if (!button || !canAct()) return;
    const item = snapshot.items.find(row => row.number === button.closest('li').value);
    if (!item?.available) return;
    if (button.dataset.side) openBoundary(item, button.dataset.side);
    else if (!item.read) mutate('mark_read', {number:item.number});
  };
  adjust.addEventListener('toggle', () => {
    if (adjust.open && dialog.open) date.scrollIntoView({block: 'nearest'});
  });
  form.onsubmit = event => {
    event.preventDefault();
    if (canAct() && snapshot.status === 'active' && form.reportValidity() && validDate(date.value) && date.value >= day)
      mutate('rewind', {start_on:date.value});
  };
  prev.onclick = () => { if (canAct() && snapshot.page > 1) refresh(snapshot.page - 1); };
  next.onclick = () => { if (canAct() && snapshot.page < snapshot.pages) refresh(snapshot.page + 1); };
  retry.onclick = () => refresh();
  function returnToPlan() {
    dialog.close();
    back();
  }
  find('[data-back]').onclick = returnToPlan;
  dialog.oncancel = event => { event.preventDefault(); returnToPlan(); };
  return () => {
    clear();
    resetCalendar();
    retry.hidden = true;
    date.value = '';
    adjust.open = false;
    dialog.showModal();
    refresh();
  };
}
