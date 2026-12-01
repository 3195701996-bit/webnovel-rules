(() => {
  'use strict';
  const id = name => document.getElementById(name);
  const form = id('config-form');
  const field = name => form.elements.namedItem(name);
  const taskId = id('shell-main').dataset.task;
  const names = {waiting:'等待任务结束', pending:'等待发送', sending:'正在提交 SMTP', sent:'SMTP 已接收',
    failed:'发送失败', uncertain:'送达未确认', cancelled:'已撤销'};
  let data, busy = false, serial = 0, receiptSignature = '', timer;
  const message = text => { id('feedback').textContent = text; };

  async function request(url, body) {
    const options = body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {};
    const response = await fetch(url, options);
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(result.error || 'HTTP ' + response.status);
    return result;
  }

  function draw() {
    if (!data) return;
    id('worker-warning').hidden = data.worker_enabled;
    id('save').disabled = busy;
    field('enabled').disabled = busy;
    id('connection').disabled = busy || !field('enabled').checked;
    const watched = taskId && data.notices.find(n => n.task === taskId && n.generation === data.task?.generation && n.state === 'waiting');
    if (taskId) {
      id('work-title').textContent = data.task?.title || '原任务已移除';
      id('work-info').textContent = watched ? '将在任务结束后发给 ' + watched.recipient :
        !data.task?.available ? '可在任务开始或恢复后开启提醒。' :
        data.config.enabled ? '收件邮箱：' + data.config.recipient : '请先保存 SMTP 设置并启用任务邮件。';
      id('watch').disabled = busy || !data.task?.available || !data.config.enabled || Boolean(watched);
    }
    const signature = JSON.stringify([data.notices,busy]);
    if (signature === receiptSignature) return;
    receiptSignature = signature;
    const list = id('notices');
    list.replaceChildren();
    id('empty').textContent = data.notices.length ? '' : '暂无提醒记录。';
    for (const notice of data.notices) {
      const item = document.createElement('li');
      const title = document.createElement('strong');
      title.textContent = notice.title;
      const detail = document.createElement('p');
      detail.textContent = [notice.outcome, names[notice.state], notice.recipient,
        new Date(notice.updated * 1000).toLocaleString(), notice.error].filter(Boolean).join(' · ');
      item.append(title, detail);
      function action(label, operation) {
        const button = document.createElement('button');
        button.type = 'button'; button.className = 'btn'; button.textContent = label; button.disabled = busy;
        button.onclick = () => {
          if (notice.state === 'uncertain' && operation === 'retry' &&
              !window.confirm('SMTP 可能已经收件。核对收件箱后仍要重发这封邮件吗？')) return;
          submit('/api/task-mail/notices/' + encodeURIComponent(notice.id), {action:operation}, '已更新提醒记录');
        };
        item.append(button);
      }
      if (['failed','uncertain'].includes(notice.state)) action('重试发送', 'retry');
      if (['waiting','pending','failed','uncertain'].includes(notice.state)) action('撤销提醒', 'cancel');
      list.append(item);
    }
  }

  async function load(fill) {
    clearTimeout(timer);
    const seq = ++serial;
    const result = await request('/api/task-mail' + (taskId ? '?task=' + encodeURIComponent(taskId) : ''));
    if (seq !== serial) return;
    data = result;
    if (fill) {
      for (const name of ['host','port','security','sender','recipient','username']) field(name).value = data.config[name];
      field('password').value = '';
      field('enabled').checked = data.config.enabled;
      id('password-help').textContent = data.config.has_password ? '已保存密码。同一服务器和账号可留空沿用。' : '免认证中继可留空。';
      id('settings').open = !data.config.enabled || (!taskId && !data.notices.length);
    }
    draw();
    if (data.notices.some(n => ['waiting','pending','sending'].includes(n.state))) {
      timer = setTimeout(() => load(false).catch(e => message('记录加载失败，可刷新重试。' + e.message)), 3000);
    }
  }
  async function submit(url, body, success, fill = false) {
    if (busy) return;
    busy = true;
    ++serial; clearTimeout(timer); draw();
    try {
      await request(url, body);
      await load(fill);
      message(success);
    } catch (e) { message(e.message); }
    finally { busy = false; draw(); id('feedback').focus({preventScroll:true}); }
  }
  form.onsubmit = event => {
    event.preventDefault();
    const enabled = field('enabled').checked;
    const cfg = {enabled};
    if (enabled) {
      for (const name of ['host','security','sender','recipient','username','password']) cfg[name] = field(name).value;
      cfg.port = Number(field('port').value);
    }
    submit('/api/task-mail/config', cfg, '邮件设置已保存', true);
  };
  field('enabled').onchange = () => { id('connection').disabled = !field('enabled').checked; };
  if (taskId) id('watch').onclick = () => submit('/api/task-mail/watch',
    {task:taskId,generation:data.task.generation}, '已为此任务开启邮件提醒');
  id('refresh').onclick = () => load(!data).catch(e => message(e.message));
  load(true).catch(e => message('加载失败，可刷新重试。' + e.message));
})();
