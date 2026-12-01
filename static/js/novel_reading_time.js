// Token ends use original UTF-16 offsets. A partly visible word still takes one word to read.
function novelUnitEnds(text) {
  const cjk = [], words = [];
  const letter = /[\p{L}\p{N}]/u;
  // Mirror engine/reading_time.py, including supplementary Han and shared kana marks.
  const eastAsian = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u{20000}-\u{2ee5f}\u{2f800}-\u{2fa1f}\u{30000}-\u{323af}\u3005-\u3007\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff\uff66-\uff9d\u1100-\u11ff\u3131-\u318e\ua960-\ua97c\uac00-\ud7a3\ud7b0-\ud7fb]/u;
  let offset = 0, wordEnd = 0, apostrophe = false;
  function endWord() {
    if (wordEnd) words.push(wordEnd);
    wordEnd = 0;
    apostrophe = false;
  }
  for (const char of text) {
    offset += char.length;
    if (eastAsian.test(char)) {
      endWord();
      cjk.push(offset);
    } else if (letter.test(char)) {
      wordEnd = offset;
      apostrophe = false;
    } else if (wordEnd && !apostrophe && /\p{M}/u.test(char)) {
      wordEnd = offset;
    } else if (wordEnd && !apostrophe && (char === "'" || char === '’')) {
      apostrophe = true;
    } else {
      endWord();
    }
  }
  endWord();
  return {cjk, words};
}

function novelUnreadCount(ends, offset) {
  let lo = 0, hi = ends.length;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (ends[mid] <= offset) lo = mid + 1;
    else hi = mid;
  }
  return ends.length - lo;
}

const NovelReadingPace = (() => {
  const key = 'novel_reading_pace_v1';
  function valid(value) { return Number.isInteger(value) && value >= 50 && value <= 1500; }
  function read() {
    let data;
    try { data = JSON.parse(localStorage.getItem(key)); } catch {}
    const pace = {cjk_cpm:300, wpm:200};
    for (const field of Object.keys(pace)) {
      if (valid(data?.[field])) {
        pace[field] = data[field];
        if (data.sampled?.[field] === data[field]) (pace.sampled ??= {})[field] = data[field];
      }
    }
    return pace;
  }
  function seconds(units, pace) {
    const numerator = 60 * (units.cjk_chars * pace.wpm + units.words * pace.cjk_cpm);
    return Math.ceil(numerator / (pace.cjk_cpm * pace.wpm));
  }
  return {key, read, valid, seconds};
})();

function bindPaceDialog(getPace, save) {
  const dialog = document.querySelector('#pace-dialog');
  const form = dialog.querySelector('form');
  const script = dialog.querySelector('select');
  const start = dialog.querySelector('#pace-start');
  const done = dialog.querySelector('#pace-done');
  const passage = dialog.querySelector('#pace-passage');
  const status = dialog.querySelector('#pace-status');
  const samples = {
    cjk_cpm:'沿岸测量从固定水准点起算。先在岸边架设仪器，记录潮尺读数，再沿同一条测线往返观测。回到起点后，把两次高差逐段相加，核对闭合差。若相邻测站出现方向相反的异常偏差，先复查尺面和记录顺序，再决定是否重测。',
    wpm:'Set the tripod on firm ground and level the instrument before taking a reading. Record the height of the staff at the first benchmark. Follow the survey line to the next station and repeat the observation. On the return trip use the same marks in reverse order. Compare the two height differences and check the field notes before adjusting the traverse.'
  };
  let sample = null;
  function reset(message) {
    if (sample) clearInterval(sample.timer);
    sample = null;
    passage.hidden = done.hidden = true;
    start.hidden = form.hidden = script.parentElement.hidden = false;
    status.textContent = message;
  }
  function syncInputs() {
    const pace = getPace();
    form.elements.cjk_cpm.value = pace.cjk_cpm;
    form.elements.wpm.value = pace.wpm;
  }
  function describe() {
    const measured = getPace().sampled?.[script.value];
    return measured ? '此速度已用短文校准。' : '此项尚无校准样本，剩余时间按设定速度估算。';
  }

  document.querySelector('#pace-open').onclick = () => {
    syncInputs();
    reset(describe());
    dialog.showModal();
  };
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => reset(''));
  script.onchange = () => reset(describe());
  form.onsubmit = event => {
    event.preventDefault();
    const pace = getPace();
    for (const field of ['cjk_cpm', 'wpm']) {
      const value = form.elements[field].valueAsNumber;
      if (value !== pace[field]) {
        pace[field] = value;
        if (pace.sampled) delete pace.sampled[field];
      }
    }
    status.textContent = save(pace) ? '已保存阅读速度。' : '速度已应用于本页，浏览器无法保存。';
  };

  function fullyVisible() {
    const rect = passage.getBoundingClientRect();
    const box = dialog.getBoundingClientRect();
    const view = window.visualViewport;
    const top = view?.offsetTop ?? 0, left = view?.offsetLeft ?? 0;
    return dialog.open && !document.hidden && document.hasFocus() && rect.height > 0 &&
      rect.top >= Math.max(top, box.top) && rect.bottom <= Math.min(top + (view?.height ?? innerHeight), box.bottom) &&
      rect.left >= Math.max(left, box.left) && rect.right <= Math.min(left + (view?.width ?? innerWidth), box.right);
  }
  function interrupt() {
    if (sample) reset('样本已中断。请重新开始，并保持整段文字在前台可见。');
  }
  // Discard an interrupted trial. A suspended event loop can miss both focus
  // events and ticks; wall time also detects sleep on systems whose monotonic clock stops.
  function check() {
    if (!sample) return false;
    const now = performance.now(), wall = Date.now();
    if (!fullyVisible() || now - sample.last > 1500 || Math.abs(wall - sample.wall) > 1500) {
      interrupt();
      return false;
    }
    sample.last = now;
    sample.wall = wall;
    return true;
  }
  window.addEventListener('blur', interrupt);
  window.addEventListener('pagehide', interrupt);
  document.addEventListener('freeze', interrupt);
  document.addEventListener('visibilitychange', () => { if (document.hidden) interrupt(); });
  dialog.addEventListener('scroll', check);
  window.addEventListener('resize', check);
  window.visualViewport?.addEventListener('resize', check);
  window.visualViewport?.addEventListener('scroll', check);
  start.onclick = () => {
    passage.lang = script.value === 'wpm' ? 'en' : 'zh-CN';
    passage.textContent = samples[script.value];
    passage.hidden = done.hidden = false;
    start.hidden = form.hidden = script.parentElement.hidden = true;
    status.textContent = '按平常速度默读整段，读完后点击上方按钮。';
    done.focus({preventScroll:true});
    passage.scrollIntoView({block:'nearest'});
    const now = performance.now();
    sample = {began:now, last:now, wall:Date.now(), timer:setInterval(check, 250)};
    check();
  };
  done.onclick = () => {
    if (!check()) return;
    const field = script.value;
    const units = novelUnitEnds(passage.textContent);
    const count = (field === 'cjk_cpm' ? units.cjk : units.words).length;
    const rate = Math.round(60000 * count / (performance.now() - sample.began));
    if (!NovelReadingPace.valid(rate)) {
      reset('有效阅读时间不足或超出速度范围，请按平常速度重读样本。');
    } else {
      const pace = getPace();
      pace[field] = rate;
      (pace.sampled ??= {})[field] = rate;
      const stored = save(pace);
      reset('已校准为每分钟 ' + rate + (field === 'cjk_cpm' ? ' 字。' : ' 词。') +
        (stored ? '' : '浏览器无法保存，此速度仅用于本页。'));
      syncInputs();
    }
    start.focus();
  };
  return {interrupt, syncInputs};
}

function bindNovelReadingTime(layout) {
  const paper = document.querySelector('#paper');
  const labels = document.querySelectorAll('.novel-eta');
  const finish = document.querySelector('#eta-finish');
  const lastPage = document.querySelector('#reader-pages [data-turn="1"]');
  let pace = NovelReadingPace.read();
  let flow = null, rows = [], total, frame = 0, completed = false;
  const completionKey = 'novel_reading_end:' + location.pathname;
  let chapterId;
  function save(p) {
    pace = p;
    schedule();
    try { localStorage.setItem(NovelReadingPace.key, JSON.stringify(p)); return true; } catch { return false; }
  }
  const dialog = bindPaceDialog(() => structuredClone(pace), save);
  function reloadPace() {
    pace = NovelReadingPace.read();
    dialog.syncInputs();
    schedule();
  }
  window.addEventListener('storage', event => {
    if (event.key === NovelReadingPace.key || event.key === null) reloadPace();
  });
  window.addEventListener('pageshow', event => { if (event.persisted) reloadPace(); });

  function setComplete(value) {
    completed = value;
    if (globalThis.readerPrivate) return;
    try {
      if (value) sessionStorage.setItem(completionKey, chapterId);
      else if (sessionStorage.getItem(completionKey) === chapterId) sessionStorage.removeItem(completionKey);
    } catch {}
  }
  finish.onclick = () => { setComplete(true); schedule(); };

  function rendered(chapter, restoredPct, rawLines) {
    dialog.interrupt();
    flow = paper.querySelector('.reader-flow');
    rows = [];
    let cjk = 0, words = 0;
    const missing = Array.isArray(chapter.unavailable_images) ? chapter.unavailable_images : [];
    const markers = new Set([...Object.keys(chapter.images ?? {}), ...missing]);
    // Match is_chapter_heading in engine/novel_locations.py, including its code-point length cutoff.
    const headingKey = text => text.replace(/^[0-9]+[、.\p{White_Space}\u001c-\u001f]*/u, '')
      .replace(/[\p{White_Space}\u001c-\u001f]+/gu, '');
    const title = chapter.name ?? '';
    const key = headingKey(title);
    const matchKey = Array.from(key).length > 2;
    let inHeading = true;
    for (const text of rawLines) {
      inHeading = inHeading && (text === title || (matchKey && headingKey(text) === key));
      // Keep one row per rendered paragraph so bookmarks and layout.capture() address the same text.
      const ends = novelUnitEnds(inHeading || markers.has(text) ? '' : text);
      rows.push({...ends, precedingCjk:cjk, precedingWords:words});
      cjk += ends.cjk.length;
      words += ends.words.length;
    }
    // Derive the total and every prefix from this same index, including for older cached responses.
    total = {cjk_chars:cjk, words};
    chapterId = JSON.stringify([chapter.url, chapter.revision]);
    completed = false;
    try { completed = restoredPct === 100 && sessionStorage.getItem(completionKey) === chapterId; } catch {}
    if (!completed) setComplete(false);
    else if (!paper.classList.contains('paged')) {
      window.scrollTo({top:document.scrollingElement.scrollHeight, behavior:'instant'});
    }
    schedule();
  }

  function remaining() {
    const anchor = layout.capture();
    const row = rows[anchor?.paragraph];
    if (!row) return total;
    // A text paragraph entirely above the reading edge has no visible character.
    const offset = anchor.offset ?? Infinity;
    return {
      cjk_chars:Math.max(0, total.cjk_chars - row.precedingCjk - row.cjk.length + novelUnreadCount(row.cjk, offset)),
      words:Math.max(0, total.words - row.precedingWords - row.words.length + novelUnreadCount(row.words, offset))
    };
  }
  function update() {
    frame = 0;
    if (!flow?.isConnected) {
      for (const label of labels) label.hidden = true;
      finish.hidden = true;
      dialog.interrupt();
      return;
    }
    const paged = paper.classList.contains('paged');
    const lastRect = flow.getBoundingClientRect();
    const mobileBar = document.querySelector('.mobile-bar').getBoundingClientRect();
    const bottom = mobileBar.height ? mobileBar.top : innerHeight;
    const atTail = paged ? lastPage.disabled : lastRect.bottom <= bottom + 1;
    if (!atTail && completed) setComplete(false);
    // Reaching the scroll stop of a long chapter is the end. On the final
    // column or a single-screen chapter the visible text may still be unread.
    const scroller = document.scrollingElement;
    const atScrollEnd = !paged && scrollY > 0 && lastRect.height > bottom &&
      scrollY + innerHeight >= scroller.scrollHeight - 1;
    if (atScrollEnd && !completed) setComplete(true);
    const units = completed ? {cjk_chars:0, words:0} : remaining();
    const seconds = NovelReadingPace.seconds(units, pace);
    const calibrated = (!units.cjk_chars || pace.sampled?.cjk_cpm) && (!units.words || pace.sampled?.wpm);
    const minutes = Math.ceil(seconds / 60);
    const text = seconds ? (calibrated ? '约剩 ' : '估算剩余 ') + minutes + ' 分钟' : '章末 · 剩余 0 分钟';
    for (const label of labels) {
      label.hidden = false;
      if (label.textContent !== text) label.textContent = text;
      label.title = '剩余 ' + units.cjk_chars + ' 字、' + units.words + ' 词，预计 ' + seconds + ' 秒';
    }
    finish.hidden = !atTail || !seconds;
  }
  function schedule() {
    if (!frame) frame = requestAnimationFrame(update);
  }
  // CSS columns scroll on the flow, the continuous reader scrolls on window.
  window.addEventListener('scroll', schedule, {capture:true, passive:true});
  window.addEventListener('resize', schedule);
  new MutationObserver(schedule).observe(document.body, {attributes:true, attributeFilter:['data-novel-tools-hidden']});
  new ResizeObserver(schedule).observe(paper);
  new MutationObserver(schedule).observe(paper, {childList:true, attributes:true, attributeFilter:['class','style']});
  paper.addEventListener('load', schedule, true);
  return {rendered, schedule};
}
