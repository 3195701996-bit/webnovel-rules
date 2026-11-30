(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const limit = 30;
  const params = new URLSearchParams(location.search);
  const minutes = inRange(Number(params.get('minutes')), 1, 1440) ? Number(params.get('minutes')) : 5;
  const page = positive(Number(params.get('page'))) ? Number(params.get('page')) : 1;
  const paceForm = $('#pace-form');
  let active;

  function inRange(value, min, max) {
    return Number.isSafeInteger(value) && value >= min && value <= max;
  }
  function positive(value) {
    return inRange(value, 1, Number.MAX_SAFE_INTEGER);
  }
  function pageUrl(number) {
    return '/library?' + new URLSearchParams({view:'short-chapters', minutes, page:number});
  }
  function startRequest() {
    active?.abort();
    active = new AbortController();
    $('#retry').hidden = true;
    return active.signal;
  }
  async function getJson(path, signal, isChapter = false) {
    const response = await fetch(path, {signal, cache:'no-store'});
    if (isChapter && [404, 409].includes(response.status)) {
      const detail = await response.json().catch(() => null);
      throw Error(detail?.error || '原章节已变化，请刷新后重新选择。');
    }
    if (!response.ok) throw Error('本地书库请求失败（HTTP ' + response.status + '）');
    return response.json();
  }
  async function list({cjk_cpm, wpm}, signal) {
    const query = new URLSearchParams({minutes, cjk_cpm, wpm, page, limit});
    const result = await getJson('/api/reading/short-chapters?' + query, signal);
    if (!Array.isArray(result.items) || !inRange(result.total, 0, Number.MAX_SAFE_INTEGER) ||
        !positive(result.page) || result.limit !== limit || result.items.length > limit ||
        !result.items.every(item => item && typeof item.book_key === 'string' && item.book_key &&
          typeof item.chapter_id === 'string' && item.chapter_id && positive(item.chapter_index) &&
          inRange(item.seconds, 0, minutes * 60))) {
      throw Error('本地书库返回了无效的短章列表');
    }
    return result;
  }
  function showError(signal, message) {
    if (signal.aborted) return;
    $('#notice').textContent = message;
    $('#retry').hidden = false;
    $('#retry').scrollIntoView({block:'nearest'});
  }

  async function openChapter(item) {
    const signal = startRequest();
    $('#notice').textContent = '正在核对本地章节…';
    try {
      const book = encodeURIComponent(item.book_key);
      const {cjk_cpm, wpm} = NovelReadingPace.read();
      const guard = new URLSearchParams({chapter_url:item.chapter_id, time_budget:minutes, cjk_cpm, wpm});
      const chapter = await getJson('/api/books/' + book + '/chapter/' + item.chapter_index + '?' + guard, signal, true);
      if (!positive(chapter.index) || chapter.url !== item.chapter_id || chapter.downloaded !== true ||
          typeof chapter.content !== 'string' || !chapter.content.trim()) {
        throw Error('原章节已变化或本地正文缺失，请刷新后重新选择。');
      }
      guard.set('ch', chapter.index);
      if (!signal.aborted) location.assign('/reader/' + book + '?' + guard);
    } catch (error) {
      showError(signal, error.message);
    }
  }

  function chapterRow(item) {
    const row = document.createElement('li');
    const button = document.createElement('button');
    button.className = 'chapter';
    const identity = document.createElement('span');
    identity.className = 'identity';
    const title = document.createElement('strong');
    title.textContent = item.chapter_title || '第 ' + item.chapter_index + ' 章';
    const book = document.createElement('span');
    book.className = 'book';
    book.textContent = (item.book_title || item.book_key) + ' · 第 ' + item.chapter_index + ' 章';
    identity.append(title, book);
    const duration = document.createElement('span');
    duration.className = 'duration';
    duration.textContent = '约 ' + Math.ceil(item.seconds / 60) + ' 分钟';
    button.append(identity, duration);
    button.onclick = () => openChapter(item);
    row.append(button);
    return row;
  }

  async function load() {
    const signal = startRequest();
    const pace = NovelReadingPace.read();
    paceForm.elements.cjk_cpm.value = pace.cjk_cpm;
    paceForm.elements.wpm.value = pace.wpm;
    $('#pace-summary').textContent = pace.cjk_cpm + ' 字/分钟 · ' + pace.wpm + ' 词/分钟';
    $('#minutes').value = minutes;
    $('#result-title').textContent = '符合条件的章节';
    $('#chapters').replaceChildren();
    $('.pager').hidden = true;
    $('#notice').textContent = '正在查找本地短章…';
    try {
      const result = await list(pace, signal);
      if (signal.aborted) return;
      const pages = Math.max(1, Math.ceil(result.total / limit));
      const resolvedPage = Math.min(result.page, pages);
      if (resolvedPage !== page) {
        location.replace(pageUrl(resolvedPage));
        return;
      }
      $('#result-title').textContent = '符合条件的章节（' + result.total + '）';
      $('#notice').textContent = result.total ? '' : '当前上限内没有已下载的章节，可调整阅读时长上限。';
      $('#chapters').replaceChildren(...result.items.map(chapterRow));
      $('#page').textContent = page + ' / ' + pages;
      $('#prev').disabled = page <= 1;
      $('#next').disabled = page >= pages;
      $('.pager').hidden = pages <= 1;
    } catch (error) {
      showError(signal, error.message);
    }
  }

  document.querySelectorAll('[data-minutes]').forEach(link => {
    if (Number(link.dataset.minutes) === minutes) link.setAttribute('aria-current', 'true');
  });
  $('#retry').onclick = load;
  $('#prev').onclick = () => location.assign(pageUrl(page - 1));
  $('#next').onclick = () => location.assign(pageUrl(page + 1));
  paceForm.onsubmit = event => {
    event.preventDefault();
    const pace = NovelReadingPace.read();
    for (const field of ['cjk_cpm', 'wpm']) {
      const value = paceForm.elements[field].valueAsNumber;
      if (value !== pace[field]) {
        pace[field] = value;
        if (pace.sampled) delete pace.sampled[field];
      }
    }
    try {
      localStorage.setItem(NovelReadingPace.key, JSON.stringify(pace));
    } catch {
      $('#notice').textContent = '浏览器无法保存阅读速度，请检查本地存储设置。';
      return;
    }
    if (page === 1) load();
    else location.assign(pageUrl(1));
  };
  window.addEventListener('storage', e => { if (!e.key || e.key === NovelReadingPace.key) load(); });
  window.addEventListener('pagehide', () => active?.abort());
  window.addEventListener('pageshow', e => { if (e.persisted) load(); });
  load();
})();
