// The device supplies the calendar day. The server owns portion boundaries and progress.
function bindNovelDailyPlan({key, beginJump, read, flushProgress}) {
  const opener = document.querySelector('#daily-plan-open');
  const dialog = document.querySelector('#novel-daily-plan');
  const find = selector => dialog.querySelector(selector);
  const form = find('form'), target = form.querySelector('input');
  const summary = find('[data-summary]'), portion = find('[data-portion]');
  const status = find('[role=status]'), retry = find('[data-retry]');
  const scheduleEntry = find('[data-schedule]');
  const controls = dialog.querySelectorAll('[data-action], [data-position]');
  const base = '/api/books/' + encodeURIComponent(key);
  const endpoint = '/daily-plan';
  let snapshot = null, replacement = '', day = '', ticket = 0, pendingWrite;
  const localDay = (now = new Date()) => [now.getFullYear(), now.getMonth() + 1, now.getDate()]
    .map((n, i) => String(n).padStart(i ? 2 : 4, '0')).join('-');
  const token = value => typeof value === 'string' && value.trim().length > 0;
  const integer = (n, min, max = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(n) && n >= min && n <= max;

  function validAnchor(a) {
    return a && token(a.url) && token(a.title) && token(a.revision) && integer(a.index, 1) &&
      integer(a.paragraph, 0) && integer(a.start, 0) && typeof a.before === 'string' && typeof a.after === 'string' &&
      typeof a.quote === 'string' && a.quote.length > 0;
  }
  function validDate(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const parsed = new Date(value + 'T00:00:00Z');
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().startsWith(value + 'T');
  }
  function validSnapshot(data) {
    if (typeof data?.eligible !== 'boolean') return false;
    const p = data.plan;
    if (p === null) return true;
    if (!p || !data.eligible || !token(p.revision) || !integer(p.total, 1) ||
        !integer(p.completed, 0, p.total) || !integer(p.target_chars, 100, 20000) ||
        typeof p.available !== 'boolean' || !validDate(p.ready_on)) return false;
    if (p.status === 'done') return p.completed === p.total && !p.available && p.portion === null;
    const part = p.portion;
    return ['active', 'paused'].includes(p.status) && p.completed < p.total &&
      p.available === (p.status === 'active' && day >= p.ready_on) &&
      part?.number === p.completed + 1 && integer(part.chars, 1) &&
      validAnchor(part.start) && validAnchor(part.end);
  }

  async function request(path, body) {
    const response = await fetch(base + path, {cache:'no-store', ...(body && {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
    })});
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const error = new Error(data?.error || '读取失败，请重新加载计划。');
      error.status = response.status;
      error.code = data?.code;
      if (path.startsWith(endpoint) && token(data?.error)) error.revision = data?.revision;
      throw error;
    }
    return data;
  }

  async function write(path, body) {
    if (pendingWrite) throw Error('正在保存计划，请稍候。');
    pendingWrite = request(path, body);
    try { return await pendingWrite; } finally { pendingWrite = null; }
  }

  function paint(message = '') {
    const plan = snapshot?.plan;
    scheduleEntry.hidden = !plan;
    scheduleEntry.disabled = !plan;
    form.hidden = !(replacement || (snapshot?.eligible && plan === null));
    form.querySelector('button').textContent = replacement ? '重新制定计划' : '创建计划';
    summary.hidden = !plan;
    summary.textContent = plan ? '已完成 ' + plan.completed + ' / ' + plan.total + ' 段 · 每段目标 ' + plan.target_chars + ' 字' : '';
    const part = plan?.portion;
    portion.hidden = !part;
    portion.textContent = part ? '第 ' + part.number + ' 段 · ' + part.chars + ' 字' : '';
    const range = find('[data-range]');
    range.hidden = !part;
    const at = a => a.title + ' · 第 ' + (a.paragraph + 1) + ' 自然段第 ' + (a.start + 1) + ' 字';
    if (part && part.start.url === part.end.url && part.start.paragraph === part.end.paragraph) {
      range.textContent = at(part.start) + ' 至第 ' + (part.end.start + 1) + ' 字';
    } else {
      range.textContent = part ? at(part.start) + ' 至 ' + at(part.end) : '';
    }
    for (const button of controls) {
      const action = button.dataset.action;
      button.hidden = action === 'pause' ? plan?.status !== 'active'
        : action === 'resume' ? plan?.status !== 'paused' : !part;
      button.disabled = !['pause', 'resume'].includes(action) && !plan?.available;
    }
    retry.hidden = true;
    let instruction = '';
    if (plan?.status === 'done') instruction = '计划已全部完成。';
    else if (plan?.status === 'paused') instruction = '计划已暂停，仍可从目录回读。';
    else if (plan && !plan.available) instruction = plan.ready_on + ' 可读下一段，仍可从目录回读。';
    else if (plan) instruction = '读完后点击「完成本段」。';
    else if (snapshot?.eligible) instruction = '每天读一段，从上次完成的地方继续。';
    else if (snapshot) instruction = '本书不支持每日分段阅读计划。';
    status.textContent = [message, instruction].filter(Boolean).join(' ');
  }

  function accept(data, message) {
    if (!validSnapshot(data)) throw Error('计划数据不完整，请重新加载。');
    snapshot = data;
    replacement = '';
    opener.hidden = !data.eligible;
    paint(message);
  }
  const {resetDay, changedDay} = watchDailyPlanDay(dialog, localDay, refresh);

  async function run(operation, {loading = false, message = ''} = {}) {
    const id = ++ticket;
    const current = () => dialog.open && id === ticket;
    if (loading) {
      snapshot = null;
      replacement = '';
      form.reset();
      paint();
    }
    form.querySelector('button').disabled = true;
    for (const button of controls) button.disabled = true;
    scheduleEntry.disabled = true;
    retry.hidden = true;
    status.textContent = message;
    try {
      await operation(() => current() && !changedDay());
    } catch (error) {
      if (!current() || changedDay()) return;
      if (!loading && error.status === 409 && ['conflict', 'locked', 'anchor_changed'].includes(error.code)) {
        refresh(error.message || '计划已在其他窗口更新。');
        return;
      }
      snapshot = null;
      replacement = '';
      if (error.status === 409 && error.code === 'edition_changed' && token(error.revision)) {
        replacement = error.revision;
        form.reset();
        paint('原书正文已变化。重新制定将替换原计划，从第 1 段开始。');
      } else {
        paint(error.message);
        retry.hidden = false;
      }
    } finally {
      if (current()) form.querySelector('button').disabled = false;
    }
  }

  function refresh(notice = '', changedEdition) {
    if (!dialog.open) return;
    day = resetDay();
    return run(async active => {
      // A reopened dialog must observe an earlier, possibly still in-flight POST.
      if (pendingWrite) await pendingWrite.catch(() => {});
      if (!active()) return;
      const data = await request(endpoint + '?day=' + day);
      if (!active()) return;
      // A non-current installment can detect an edit outside the primary plan's
      // checked range. Offer the existing rebuild flow only for that revision.
      if (token(changedEdition) && data?.plan?.revision === changedEdition)
        throw Object.assign(Error('原书正文已变化。'), {status:409, code:'edition_changed', revision:changedEdition});
      accept(data, notice);
    }, {loading:true, message:'正在读取计划…'});
  }

  function mutate(action) {
    if (changedDay()) return;
    const p = snapshot?.plan;
    const body = {action, day, revision:p?.revision ?? replacement};
    if (action === 'create') {
      if (!(replacement || (snapshot?.eligible && p === null)) || !form.reportValidity()) return;
      body.target_chars = target.valueAsNumber;
      if (!integer(body.target_chars, 100, 20000)) return;
    } else if (!p || (action === 'complete' && !p.available) ||
        (action === 'pause' && p.status !== 'active') || (action === 'resume' && p.status !== 'paused')) return;
    if (pendingWrite) return;
    run(async active => {
      const data = await write(endpoint, body);
      if (active()) accept(data);
    }, {message:'正在保存计划…'});
  }

  async function readBoundary(anchor, active, owner) {
    const stale = '原文位置已变化，请核对后再打开。';
    let result;
    try {
      result = await request('/locations/resolve', {anchor, read:true});
    } catch (error) {
      if (error.status === 409) throw Object.assign(Error(stale), {status:409, code:'anchor_changed'});
      throw error;
    }
    if (!active()) return;
    const match = result?.items?.[0];
    // Unlike a general excerpt, an installment cannot relocate to another
    // occurrence of the quote, even in the same chapter revision.
    if (result?.count !== 1 || result.items?.length !== 1 || !match ||
        !['url', 'revision', 'index', 'paragraph', 'start', 'quote'].every(k => match[k] === anchor[k]) ||
        result.chapter?.url !== anchor.url || result.chapter.index !== anchor.index || result.chapter.revision !== anchor.revision)
      throw Object.assign(Error(stale), {status:409, code:'anchor_changed'});
    await read(result.chapter, anchor, active, owner, stale);
  }

  function openBoundary(side) {
    if (changedDay() || !snapshot?.plan?.available) return;
    const anchor = snapshot.plan.portion[side];
    const pending = beginJump();
    run(async active => {
      await readBoundary(anchor, () => active() && pending(), dialog);
      if (active()) paint();
    }, {message:'正在核对原文位置…'});
  }

  const openSchedule = bindNovelDailySchedule({
    base, localDay, validDate, validAnchor, request, write, waitForWrite:() => pendingWrite?.catch(() => {}),
    beginJump, readBoundary,
    back(changedEdition) {
      dialog.showModal();
      refresh('', changedEdition).then(() => {
        if (dialog.open && !scheduleEntry.hidden && document.activeElement === find('[data-close]'))
          scheduleEntry.focus();
      });
    }
  });
  scheduleEntry.onclick = () => {
    if (changedDay() || !snapshot?.plan || pendingWrite) return;
    dialog.close();
    openSchedule();
  };
  opener.onclick = () => { flushProgress(); dialog.showModal(); refresh(); };
  find('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    if (!dialog.open) ++ticket;
  });
  form.onsubmit = event => { event.preventDefault(); mutate('create'); };
  for (const button of controls) button.onclick = () => button.dataset.position
    ? openBoundary(button.dataset.position) : mutate(button.dataset.action);
  retry.onclick = () => refresh();
}

// Both dialogs use the device calendar, including on wake from a suspended tab.
function watchDailyPlanDay(dialog, localDay, refresh) {
  let day, timer;
  function resetDay() {
    clearTimeout(timer);
    const now = new Date(), next = new Date(now);
    next.setHours(24, 0, 0, 0);
    timer = setTimeout(() => refresh(), next - now);
    day = localDay(now);
    return day;
  }
  function changedDay() {
    if (!dialog.open || day === localDay()) return false;
    refresh();
    return true;
  }
  window.addEventListener('focus', changedDay);
  window.addEventListener('pageshow', changedDay);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) changedDay(); });
  dialog.addEventListener('close', () => { if (!dialog.open) clearTimeout(timer); });
  return {resetDay, changedDay};
}
