'use strict';

const releaseLanguages = Intl.DisplayNames && new Intl.DisplayNames(['zh-CN'], {type: 'language'});

function releaseLanguage(code) {
  if (!code) return '语言未知';
  if (code === 'zh') return '简体中文';
  try { return releaseLanguages?.of(code) || code; }
  catch { return code; }
}

function mangaReleaseLabel(chapter) {
  const release = chapter.release;
  const groups = (release?.groups || []).map(group => group.name || '未知译组');
  return [releaseLanguage(release?.language), groups.join('、') || '未知译组',
    release?.published_at?.slice(0, 10)].filter(Boolean).join(' · ');
}

function bindReleasePreference(panel, comicId, isLocal, reloadDetail, invalidatePreview) {
  if (!panel) return;
  const form = panel.querySelector('form');
  const fields = form.querySelector('fieldset');
  const {language, group, fallback} = form.elements;
  const save = form.querySelector('button');
  const refresh = panel.querySelector('[data-refresh]');
  const retry = panel.querySelector('[data-retry]');
  const status = panel.querySelector('[role=status]');
  const endpoint = '/api/manga/mangadex/' + encodeURIComponent(comicId) + '/release-preference';
  let saved, languages = [], busy = false;

  function choice() {
    return {language: language.value, group_id: group.value, allow_fallback: fallback.checked};
  }
  function sync() {
    fields.disabled = busy || !saved;
    group.disabled = !language.value;
    fallback.disabled = !group.value;
    const policy = panel.querySelector('[data-policy]');
    policy.textContent = group.value && !fallback.checked ? '缺话时等待首选译组发布。' : '';
    save.disabled = !saved || (saved.language === language.value && saved.group_id === group.value &&
      saved.allow_fallback === fallback.checked);
    refresh.disabled = retry.disabled = busy;
  }
  function showGroups(id, allowFallback) {
    const groups = languages.find(row => row.id === language.value)?.groups || [];
    group.replaceChildren(new Option('全部译组', ''));
    for (const row of groups) group.add(new Option(row.name || '未知译组', row.id));
    if (id && !groups.some(row => row.id === id)) group.add(new Option('当前目录未列出的译组', id));
    group.value = id;
    fallback.checked = !!id && allowFallback;
    sync();
  }
  function display(value) {
    language.replaceChildren(new Option('全部语言', ''));
    for (const row of languages) language.add(new Option(releaseLanguage(row.id), row.id));
    if (value.language && !languages.some(row => row.id === value.language))
      language.add(new Option(releaseLanguage(value.language), value.language));
    language.value = value.language;
    showGroups(value.group_id, value.allow_fallback);
  }
  async function request(action) {
    if (busy) return;
    const draft = saved ? choice() : null;
    if (action === 'read') saved = null;
    busy = true;
    if (action === 'save') invalidatePreview(true);
    sync();
    retry.hidden = true;
    status.textContent = {read:'正在读取本地设置…', refresh:'正在从 MangaDex 刷新目录…', save:'正在保存…'}[action];
    try {
      const response = await fetch(endpoint + (action === 'refresh' ? '?refresh=1' : ''),
        action === 'save' ? {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(draft)} :
          {cache:'no-store'});
      const data = await response.json();
      if (!response.ok || !data.preference || !Array.isArray(data.languages))
        throw Error(data.error || '译本设置不可用');
      languages = data.languages;
      saved = data.preference;
      display(action === 'refresh' && draft ? draft : saved);
      if (action === 'refresh') await reloadDetail();
      status.textContent = action === 'save' ? '已保存本书译本偏好。' : !languages.length ?
        (isLocal() ? '本地暂无译本资料，可到完整目录刷新。' : '本地暂无译本资料，可刷新译本目录。') :
        action === 'refresh' ? '译本目录已刷新。' : '';
    } catch (error) {
      status.textContent = '操作失败：' + error.message;
      retry.hidden = !!saved;
    } finally {
      busy = false;
      if (action === 'save') invalidatePreview(false);
      sync();
    }
  }
  language.onchange = () => showGroups('', false);
  group.onchange = () => { if (!group.value) fallback.checked = false; sync(); };
  fallback.onchange = sync;
  form.addEventListener('change', () => { status.textContent = save.disabled ? '' : '尚未保存。'; });
  form.onsubmit = event => { event.preventDefault(); if (!save.disabled) void request('save'); };
  refresh.onclick = () => request('refresh');
  retry.onclick = () => request('read');
  panel.addEventListener('toggle', () => {
    if (panel.open) {
      refresh.hidden = isLocal();
      void request('read');
    }
  });
  panel.closest('dialog').addEventListener('close', () => { panel.open = false; });
}
