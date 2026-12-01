(() => {
  const byId = id => document.getElementById(id);
  const uid = byId('shell-main').dataset.uid;
  const api = '/api/sources/' + encodeURIComponent(uid);
  const selector = byId('stage');
  const fields = byId('field-list');
  const url = byId('sample-url');
  const sample = byId('sample');
  const modes = document.querySelectorAll('[name=sample-mode]');
  const drafts = new Map();
  let source, current, pendingPreview, saving = false, comparing = false;

  const back = byId('back');
  const ref = document.referrer && new URL(document.referrer);
  if (ref && ref.origin === location.origin && ref.pathname === '/sources') {
    const fallback = new URL(back.href);
    fallback.search = ref.search;
    readerChildParent.set(fallback.href, back.textContent, origin =>
      window.navigation?.currentEntry && origin.pathname === '/sources' ? '← 返回来源管理' : '');
  }

  function node(tag, text) {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  }
  function values(stage) {
    return Object.fromEntries(stage.fields.map(f => [f.key, f.rule]));
  }
  function matchesRules(stage, rules) {
    return stage.fields.length === Object.keys(rules).length && stage.fields.every(f => rules[f.key] === f.rule);
  }
  function dirty(draft) {
    return draft.stage.fields.some(f => draft.rules[f.key] !== f.rule);
  }
  function newDraft(stage, dto) {
    return {stage, rules:values(stage), revision:dto.revision, url:dto.base_url || '',
      sample:'', mode:'url', note:'', conflict:false, latest:null};
  }
  function updateButtons() {
    const locked = saving || comparing;
    selector.disabled = locked;
    fields.disabled = saving;
    byId('save').disabled = locked || source.adapter || current.conflict || !dirty(current);
    byId('compare').disabled = locked;
    byId('adapter').hidden = !source.adapter;
    byId('conflict').hidden = !current.conflict;
    const draftLabel = source.adapter ? '试跑草稿' : '未保存';
    byId('save-status').textContent = current.note || (dirty(current) ? draftLabel : '');
    for (const option of selector.options) {
      const draft = drafts.get(option.value);
      const label = draft.stage.label + (dirty(draft) ? ' · ' + draftLabel : '');
      if (option.text !== label) option.text = label;
    }
  }
  function clearPreview(message) {
    pendingPreview?.abort();
    pendingPreview = null;
    byId('steps').replaceChildren();
    byId('sample-address').textContent = '';
    byId('preview-status').removeAttribute('data-error');
    byId('preview-status').textContent = message;
  }
  function edited() {
    current.note = '';
    clearPreview('草稿或样本已变更，请重新试跑。');
    if (current.latest) renderConflict();
    updateButtons();
  }
  function renderMode() {
    const paste = current.mode === 'paste';
    for (const radio of modes) radio.checked = radio.value === current.mode;
    byId('paste-area').hidden = !paste;
    sample.required = paste;
    byId('url-label').textContent = paste ? '样本基准 URL（用于解析相对地址）' : '样本 URL';
  }
  function renderConflict() {
    const area = byId('latest');
    area.replaceChildren();
    byId('compare').hidden = !!current.latest;
    byId('rebase').hidden = true;
    byId('conflict-message').textContent = current.conflict ? '书源版本已更新。草稿已保留，请核对最新规则。' : '';
    if (!current.latest) return;
    const stage = current.latest.stages.find(s => s.id === current.stage.id);
    if (!stage) {
      area.textContent = '最新版本已移除此阶段，可在上方复制草稿。';
      return;
    }
    area.append(node('h3', '服务器上的最新规则'));
    for (const field of stage.fields) {
      area.append(node('strong', field.label), node('pre', field.rule || '（空）'));
    }
    const keys = new Set(stage.fields.map(f => f.key));
    if (current.stage.fields.some(f => !keys.has(f.key) && current.rules[f.key] !== f.rule)) {
      area.append(node('p', '最新版本已移除你修改的字段，请先复制对应草稿。'));
      return;
    }
    byId('rebase').hidden = false;
  }
  function render(keepPreview = false) {
    fields.replaceChildren();
    for (const field of current.stage.fields) {
      const input = document.createElement('textarea');
      input.id = 'rule-' + field.key;
      input.rows = 2;
      input.spellcheck = false;
      input.value = current.rules[field.key];
      const label = node('label', field.label);
      label.htmlFor = input.id;
      label.append(node('small', field.key));
      input.addEventListener('input', () => {
        current.rules[field.key] = input.value;
        edited();
      });
      fields.append(label, input);
    }
    url.value = current.url;
    sample.value = current.sample;
    renderMode();
    if (!keepPreview) clearPreview('尚未试跑本阶段草稿。');
    renderConflict();
    updateButtons();
  }
  function setSource(dto) {
    source = dto;
    byId('source-name').textContent = dto.name;
    document.title = dto.name + ' · 编辑与试跑规则';
  }
  async function load() {
    byId('retry').hidden = true;
    byId('load-status').textContent = '正在读取书源规则…';
    try {
      const dto = await requestJSON(api + '/rule-editor');
      if (!dto.stages?.length) throw new Error('此源没有可用阶段');
      setSource(dto);
      selector.replaceChildren();
      for (const stage of dto.stages) {
        drafts.set(stage.id, newDraft(stage, dto));
        selector.add(new Option(stage.label, stage.id));
      }
      current = drafts.get(selector.value);
      render();
      byId('load-status').textContent = '';
      byId('editor').hidden = false;
    } catch (e) {
      byId('load-status').textContent = '读取失败。' + e.message;
      byId('retry').hidden = false;
    }
  }
  function focusSection(heading) {
    heading.focus({preventScroll:true});
    heading.scrollIntoView({block:'start', behavior:'instant'});
  }
  for (const jump of document.querySelectorAll('.section-jump')) {
    jump.addEventListener('click', event => {
      if (event.button !== 0 || event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) return;
      event.preventDefault();
      focusSection(byId(jump.hash.slice(1)));
    });
  }
  selector.onchange = () => { current = drafts.get(selector.value); render(); };
  url.oninput = () => { current.url = url.value; edited(); };
  sample.oninput = () => { current.sample = sample.value; edited(); };
  for (const radio of modes) radio.onchange = () => {
    current.mode = radio.value;
    renderMode();
    edited();
  };

  function showResult(result) {
    const status = byId('preview-status');
    const steps = result.steps;
    status.toggleAttribute('data-error', !result.ok);
    status.textContent = result.ok ? '本阶段试跑通过。' : '本阶段试跑未通过，请查看字段结果。';
    if (result.sample_url) byId('sample-address').textContent = '样本地址 ' + result.sample_url;
    const list = steps.find(s => s.field === 'bookList' || s.field === 'chapterList');
    for (const step of steps) {
      const row = document.createElement('li');
      row.append(node('strong', step.label + ' · ' + (step.count ? '命中 ' + step.count + ' 项' : '未命中')));
      if (step.error) {
        const reason = node('p', step.error);
        reason.setAttribute('data-error', '');
        row.append(reason);
      }
      for (const value of step.values) row.append(node('pre', value));
      byId('steps').append(row);
    }
    const hasHits = key => steps.some(step => step.field === key && step.count > 0);
    if (result.stage === 'search' && !result.ok && result.matched_rows === 0 && hasHits('name') && hasHits('bookUrl')) {
      status.append(' 已检查的结果中，没有一条同时具备书名和链接。');
    }
    if (list?.count > 64) status.append(' 子字段仅抽查前 64 行。');
    else if (Number.isInteger(result.inspected)) status.append(' 已检查 ' + result.inspected + ' 行。');
  }
  byId('preview-form').onsubmit = async event => {
    event.preventDefault();
    clearPreview('正在试跑当前草稿…');
    const controller = new AbortController();
    pendingPreview = controller;
    const body = {stage:current.stage.id, rules:{...current.rules}, url:current.url.trim()};
    if (current.mode === 'paste') body.sample = current.sample;
    try {
      const result = await requestJSON(api + '/rule-preview', {method:'POST', body, signal:controller.signal, timeout:30000});
      if (controller.signal.aborted) return;
      if (result.stage !== body.stage || !Array.isArray(result.steps)) throw new Error('返回的试跑结果与阶段不符');
      showResult(result);
    } catch (e) {
      if (controller.signal.aborted) return;
      byId('preview-status').setAttribute('data-error', '');
      byId('preview-status').textContent = '试跑失败。' + e.message;
    } finally {
      if (pendingPreview === controller) {
        pendingPreview = null;
        if (matchMedia('(max-width:899px)').matches && document.activeElement === event.submitter) {
          focusSection(byId('result-title'));
        }
      }
    }
  };

  // Carry only locally edited fields onto a reviewed version. Untouched fields
  // keep their server values. Another stage with concurrent edits needs its own review.
  function adopt(draft, stage, revision, keepEdits) {
    const rules = values(stage);
    if (keepEdits) for (const field of draft.stage.fields) {
      if (Object.hasOwn(rules, field.key) && draft.rules[field.key] !== field.rule) rules[field.key] = draft.rules[field.key];
    }
    Object.assign(draft, {stage, revision, rules, latest:null, conflict:false, note:''});
  }
  byId('save').onclick = async () => {
    if (saving || source.adapter || current.conflict || !dirty(current)) return;
    saving = true;
    current.note = '正在保存…';
    updateButtons();
    try {
      const dto = await requestJSON(api + '/rule-editor', {method:'POST',
        body:{revision:current.revision, stage:current.stage.id, rules:{...current.rules}}});
      const savedStage = dto.stages.find(s => s.id === current.stage.id);
      const keepPreview = matchesRules(savedStage, current.rules);
      setSource(dto);
      for (const stage of dto.stages) {
        const draft = drafts.get(stage.id);
        if (!draft) continue;
        if (draft === current || !dirty(draft)) adopt(draft, stage, dto.revision, false);
        else if (matchesRules(stage, values(draft.stage))) adopt(draft, stage, dto.revision, true);
      }
      render(keepPreview);
      current.note = '已保存此阶段规则。';
    } catch (e) {
      if (e.status === 409) {
        current.conflict = true;
        current.note = '';
        renderConflict();
      } else current.note = '保存失败，草稿已保留。' + e.message;
    } finally {
      saving = false;
      updateButtons();
      if (current.conflict) byId('compare').focus();
    }
  };
  byId('compare').onclick = async () => {
    comparing = true;
    updateButtons();
    try {
      current.latest = await requestJSON(api + '/rule-editor');
      renderConflict();
      if (!byId('rebase').hidden) byId('rebase').focus();
    } catch (e) {
      byId('conflict-message').textContent = '读取最新规则失败，草稿已保留。' + e.message;
    } finally { comparing = false; updateButtons(); }
  };
  byId('rebase').onclick = () => {
    const dto = current.latest;
    setSource(dto);
    adopt(current, dto.stages.find(s => s.id === current.stage.id), dto.revision, true);
    render();
    current.note = source.adapter ? '已保留试跑草稿。' : '已合并到最新版本，核对后可保存。';
    updateButtons();
    fields.querySelector('textarea')?.focus();
  };
  byId('retry').onclick = load;
  load();
})();
