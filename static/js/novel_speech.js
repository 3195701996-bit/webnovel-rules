// Speech owns a single utterance. Cancel its generation before calling the platform:
// cancel() can deliver late start, end or error events from an older paragraph.
function bindNovelSpeech({book, chapter, lines, visible, place, catalog, openChapter, publication, display}) {
  const dialog = document.querySelector('#novel-speech');
  const trigger = document.querySelector('#speech-open');
  const compact = matchMedia('(max-width:768px)');
  const positionTrigger = () => {
    const anchor = document.querySelector(compact.matches ? '#m-settings' : '#desktop-settings');
    const focused = document.activeElement === trigger;
    anchor.before(trigger);
    if (focused) trigger.focus({preventScroll:true});
  };
  positionTrigger();
  compact.addEventListener('change', positionTrigger);
  const el = name => dialog.querySelector('[data-' + name + ']');
  const storeKey = 'novel-speech-position:1:' + book;
  let synth;
  let voices = [], remoteChoice = null, mode = 'idle', generation = 0, utterance = null;
  let settings = {};
  try { settings = JSON.parse(localStorage.getItem('novel-speech-settings:1')) || {}; } catch {}
  const options = Array.from(dialog.querySelectorAll('[data-role]'));
  for (const input of options) input.checked = settings[input.dataset.role] === true;
  let material = null;
  let readingRequest = null;
  function saveSettings() {
    try { localStorage.setItem('novel-speech-settings:1', JSON.stringify(settings)); } catch {}
  }
  let paragraph = -1, offset = 0, selectedUrl = '', expectedUrl = '';
  let startup, timer, deadline = 0, review = null;

  let sample = null;
  let pronounce = text => ({text});
  let previousText = null, previousPronunciation = '';
  function spokenText(text) {
    if (previousText !== text) {
      previousText = text;
      previousPronunciation = pronounce(text).text;
    }
    return previousPronunciation;
  }
  function status(message) { el('status').textContent = message; }
  function nodes() { return document.querySelector('#paper .body')?.children; }
  function textAt(i) {
    if (publication()) {
      const ch = chapter();
      if (!material || material.chapter_url !== ch?.url || material.revision !== ch?.revision) return '';
      const included = material.paragraphs[i]?.filter(part => part.role === 'text' || settings[part.role] === true);
      return included ? display(included.map(part => part.text).join('')) : '';
    }
    const image = chapter()?.images?.[lines()[i]];
    if (image) return settings.image && !image.decorative ? display(image.alt || '') : '';
    return nodes()?.[i]?.textContent || '';
  }
  async function prepareMaterial() {
    readingRequest?.abort();
    el('material-error').hidden = true;
    el('material-retry').hidden = true;
    const ch = chapter();
    if (!publication() || !ch?.downloaded || (material?.chapter_url === ch.url && material.revision === ch.revision))
      return true;
    material = null;
    const request = new AbortController();
    readingRequest = request;
    const current = () => !request.signal.aborted && dialog.open && ch.url === chapter()?.url &&
      ch.revision === chapter()?.revision;
    try {
      const params = new URLSearchParams({chapter_url:ch.url, revision:ch.revision});
      const response = await fetch('/api/books/' + encodeURIComponent(book) + '/speech-segments?' + params,
        {signal:request.signal, cache:'no-store'});
      const data = await response.json();
      if (!current()) return false;
      if (!response.ok) throw Error(data.error || '无法读取本章朗读标记');
      if (data.chapter_url !== ch.url || data.revision !== ch.revision || !Array.isArray(data.paragraphs) ||
          data.paragraphs.length !== lines().length || !data.paragraphs.every(row => Array.isArray(row) &&
            row.every(part => ['text','image','note','page'].includes(part?.role) && typeof part.text === 'string')))
        throw Error('本章标记与正文位置不一致，请重新打开本章。');
      material = data;
      return true;
    } catch (error) {
      if (current()) {
        el('material-error').textContent = error.message || '无法读取本章朗读标记';
        el('material-error').hidden = false;
        el('material-retry').hidden = false;
      }
      return false;
    }
  }
  function findText(i, step) {
    const length = lines().length;
    while (i >= 0 && i < length) {
      if (textAt(i).trim()) return i;
      i += step;
    }
    return -1;
  }
  function record() {
    try {
      const r = JSON.parse(localStorage.getItem(storeKey));
      return typeof r?.url === 'string' && typeof r.raw === 'string' && r.raw &&
        Number.isSafeInteger(r.paragraph) && r.paragraph >= 0 ? r : null;
    } catch { return null; }
  }
  function contextAt(i, raw = lines()) {
    return [raw[i-1]?.slice(-32), raw[i+1]?.slice(0,32)];
  }
  function contextText(pair) {
    return [pair?.[0] && '上段末尾「' + pair[0] + '」', pair?.[1] && '下段开头「' + pair[1] + '」']
      .filter(Boolean).join(' · ');
  }
  function remember() {
    if (globalThis.readerPrivate) return;
    const ch = chapter();
    if (!ch?.url || !ch.revision) {
      el('storage').textContent = '这章缺少稳定标识，无法保存停读段。';
      return;
    }
    try {
      localStorage.setItem(storeKey, JSON.stringify({url:ch.url, title:ch.name, revision:ch.revision,
        paragraph, raw:lines()[paragraph], context:contextAt(paragraph)}));
      el('restore').hidden = false;
    } catch { el('storage').textContent = '浏览器未能保存停读位置。'; }
  }
  const voiceKey = v => JSON.stringify([v.localService, v.voiceURI, v.name, v.lang]);
  function voice() {
    const choice = voices.find(v => voiceKey(v) === el('voice').value);
    return choice && (choice.localService || remoteChoice === voiceKey(choice)) ? choice : null;
  }
  function paint() {
    const ch = chapter(), ready = !!textAt(paragraph).trim() && ch?.downloaded && ch.url === selectedUrl;
    el('position').textContent = ready ? ch.name + ' · 第 ' + (paragraph + 1) + ' 段' : '当前没有可朗读的本地段落';
    el('excerpt').textContent = ready ? textAt(paragraph) : '';
    el('play').textContent = mode === 'playing' ? '暂停' : mode === 'paused' ? '继续朗读' : '开始朗读';
    el('play').disabled = sample !== null || !ready || !voice() || mode === 'loading' || !!review;
    el('play').setAttribute('aria-disabled', String(el('play').disabled || ['starting','pausing','resuming'].includes(mode)));
    const current = catalog().findIndex(row => row.url === selectedUrl);
    el('prev').disabled = sample !== null || !ready || mode === 'loading' || !!review ||
      (findText(paragraph - 1, -1) < 0 && !catalog()[current - 1]?.downloaded);
    el('next').disabled = sample !== null || !ready || mode === 'loading' || !!review;
    el('stop').disabled = mode === 'idle' && !deadline;
    el('sample').disabled = !voice() || mode !== 'idle' || !!review || !!deadline;
    el('timer').disabled = sample !== null;
  }
  function refreshVoices(reset) {
    const previous = reset ? null : el('voice').value;
    try { voices = synth && window.SpeechSynthesisUtterance ? synth.getVoices() : []; }
    catch { voices = []; }
    voices = [...voices].sort((a,b) => Number(b.localService) - Number(a.localService));
    const local = voices.filter(v => v.localService);
    const preferred = local.find(v => voiceKey(v) === settings.voice) || local.find(v => /^zh/i.test(v.lang)) || local.find(v => v.default) || local[0];
    const choice = voices.find(v => voiceKey(v) === previous && (v.localService || remoteChoice === previous)) || preferred;
    el('voice').replaceChildren(new Option('选择声音', ''), ...voices.map(v =>
      new Option((v.localService ? '本机' : '联网') + ' · ' + v.name + ' · ' + v.lang, voiceKey(v))));
    el('voice').value = choice ? voiceKey(choice) : '';
    el('voice-help').textContent = !synth || !window.SpeechSynthesisUtterance ? '此浏览器不支持系统语音朗读。' :
      !voices.length ? '未找到可用声音。请检查系统语音设置，声音就绪后会自动列出。' :
      !local.length || choice && !choice.localService ? '联网声音会将朗读文本发送给语音服务。' : '使用本机声音可离线朗读。';
    paint();
  }
  function cancelUtterance() {
    ++generation;
    expectedUrl = '';
    clearTimeout(startup);
    if (utterance) {
      utterance = null;
      synth.cancel();
    }
  }
  function clearTimer() {
    clearTimeout(timer);
    deadline = 0;
    el('deadline').textContent = '';
    el('cancel-timer').hidden = true;
  }
  function stop(message) {
    if (sample !== null) el('sample-status').textContent = message;
    sample = null;
    cancelUtterance();
    clearTimer();
    mode = 'idle';
    offset = 0;
    status(message);
    paint();
  }
  function expired() {
    if (!deadline || Date.now() < deadline) return false;
    stop('睡眠定时已到，朗读已停止。');
    return true;
  }
  function select(i, scroll) {
    paragraph = i;
    offset = 0;
    selectedUrl = chapter()?.url || '';
    if (scroll && i >= 0) place(i);
    paint();
  }
  function currentVisible() {
    const i = findText(Math.max(0, visible()?.paragraph ?? 0), 1);
    const node = nodes()?.[i];
    const flow = node?.closest('.reader-flow').getBoundingClientRect();
    const bar = document.querySelector('.mobile-bar');
    const bottom = bar.offsetHeight ? bar.getBoundingClientRect().top : innerHeight;
    const inView = node && [...node.getClientRects()].some(r =>
      r.bottom > Math.max(0, flow.top) && r.top < Math.min(bottom, flow.bottom) &&
      r.right > Math.max(0, flow.left) && r.left < Math.min(innerWidth, flow.right));
    select(inView ? i : -1, false);
  }
  function abandonReview() {
    review = null;
    el('review').hidden = true;
  }
  function interrupt(message = '阅读位置已变化，朗读已停止。') {
    if (!dialog.open && mode === 'idle') return;
    abandonReview();
    stop(message);
    selectedUrl = '';
    paint();
  }

  function speak() {
    if (expired()) return;
    const v = voice();
    if (!v || (!v.localService && !navigator.onLine)) {
      stop(v ? '当前离线，请选择本机声音。' : '请选择可用的系统声音。');
      return;
    }
    if (document.hidden || !dialog.open || (sample === null && selectedUrl !== chapter()?.url)) {
      stop('朗读已停止。');
      return;
    }
    const text = spokenText(sample ?? textAt(paragraph));
    // Short units work with engines that reject long utterances. Keep the
    // cursor in UTF-16 units (the unit of SpeechSynthesisEvent.charIndex).
    const rest = text.slice(offset);
    let chunk = rest.slice(0, 240).replace(/[\uD800-\uDBFF]$/, '');
    if (rest.length > chunk.length) {
      const split = chunk.match(/^([\s\S]*[。！？；.!?;\s])/u);
      if (split) chunk = split[1];
    }
    if (!chunk) { stop('这段没有可朗读的文字。'); return; }
    const start = offset, token = generation;
    const u = new SpeechSynthesisUtterance(chunk);
    u.voice = v;
    u.lang = v.lang;
    u.rate = Number(el('rate').value);
    utterance = u;
    mode = 'starting';
    status('正在等待语音引擎。');
    paint();
    let started = false;
    const live = () => token === generation && u === utterance && !expired();
    u.onstart = () => {
      if (!live() || started) return;
      clearTimeout(startup);
      started = true;
      mode = 'playing';
      if (sample === null) {
        if (start === 0) remember();
        status('正在朗读');
      } else el('sample-status').textContent = '正在试听例句。';
      paint();
    };
    u.onpause = () => {
      if (!live() || mode !== 'pausing') return;
      clearTimeout(startup);
      mode = 'paused';
      status('已暂停');
      paint();
    };
    u.onresume = () => {
      if (!live() || mode !== 'resuming') return;
      clearTimeout(startup);
      mode = 'playing';
      status('正在朗读');
      paint();
    };
    u.onboundary = e => {
      if (live() && Number.isInteger(e.charIndex) && e.charIndex >= 0 && e.charIndex < chunk.length)
        offset = start + e.charIndex;
    };
    u.onerror = e => {
      if (live()) stop('语音引擎未能朗读（' + (e.error || '未知错误') + '）。可重新选择声音。');
    };
    u.onend = () => {
      if (!live()) return;
      clearTimeout(startup);
      utterance = null;
      if (!started) { stop('语音引擎未确认开始朗读。'); return; }
      if (mode === 'paused' || mode === 'pausing') {
        mode = 'paused';
        status('已暂停');
        paint();
        return;
      }
      offset = start + chunk.length;
      if (offset < text.length) speak();
      else if (sample !== null) stop('试听结束。');
      else advance(1, true);
    };
    startup = setTimeout(() => { if (live()) stop('语音引擎未响应，请检查系统声音后重试。'); }, 8000);
    try {
      if (synth.paused) synth.resume();
      synth.speak(u);
    } catch { stop('系统语音引擎不可用。'); }
  }
  function stepTo(i, playing) {
    cancelUtterance();
    mode = 'idle';
    select(i, true);
    if (playing) speak();
    else status('已定位，可开始朗读。');
  }
  async function load(url, accept) {
    cancelUtterance();
    const token = generation;
    expectedUrl = url;
    mode = 'loading';
    status('正在定位本地章节…');
    paint();
    const active = () => generation === token && dialog.open && !expired();
    try {
      const opened = await openChapter(url, active, accept);
      if (!active()) return false;
      const ready = opened && await prepareMaterial();
      if (!active()) return false;
      mode = 'idle';
      expectedUrl = '';
      paint();
      return ready;
    } catch (error) {
      if (active()) stop(error.message || '本地章节读取失败。');
      return false;
    }
  }
  async function advance(step, playing) {
    const i = findText(paragraph + step, step);
    if (i >= 0) { stepTo(i, playing); return; }
    const rows = catalog(), current = rows.findIndex(r => r.url === selectedUrl);
    if (current < 0) { stop('章节身份已变化，请重新选择。'); return; }
    for (let pos = current + step; pos >= 0 && pos < rows.length; pos += step) {
      const next = rows[pos];
      if (!next.downloaded) { stop((step > 0 ? '下一章' : '上一章') + '尚未下载，朗读到此结束。'); return; }
      if (!await load(next.url)) return;
      const first = findText(step > 0 ? 0 : lines().length - 1, step);
      select(first, true);
      if (first < 0) continue;
      if (playing) speak();
      else status('已定位，可开始朗读。');
      return;
    }
    stop(step > 0 ? '已读到最后一章。' : '已到第一章。');
  }

  bindNovelAliasEditor(book, rules => {
    pronounce = NovelNameAliases.projector(rules, text => text);
    previousText = null;
    if (mode !== 'idle') stop('发音规则已更改，可重新朗读。');
  }, {prefix:'pronunciation', storagePrefix:'novel-speech-pronunciation:1:', setting:'发音规则',
    labels:['正文词语', '替换读音']});

  el('sample').onclick = () => {
    if (el('sample').disabled) return;
    const typed = dialog.querySelector('#speech-sample').value.trim();
    const first = textAt(paragraph).match(/^[^。！？.!?]*[。！？.!?]?/u)?.[0] || '';
    const value = typed || Array.from(first).slice(0, 200).join('').trim();
    if (!value) {
      el('sample-status').textContent = '请输入要试听的例句。';
      return;
    }
    sample = value;
    offset = 0;
    el('sample-status').textContent = '正在准备试听。';
    speak();
  };
  el('restore').onclick = async () => {
    const r = record();
    if (!r) { status('此版本没有已保存的停读段。'); return; }
    abandonReview();
    stop('');
    const opened = await load(r.url, (ch, raw) => {
      const eligible = raw.map((s,i) => i).filter(i => !ch.images?.[raw[i]] ||
        (settings.image && ch.images[raw[i]].alt && !ch.images[raw[i]].decorative));
      const matches = eligible.filter(i => raw[i] === r.raw);
      if (ch.revision === r.revision && matches.length === 1 && matches[0] === r.paragraph) return true;
      review = {url:r.url, revision:ch.revision, raw};
      el('original').textContent = ['上次停在「' + r.raw + '」', contextText(r.context)].filter(Boolean).join(' · ');
      el('context').textContent = '';
      const candidates = matches.length ? matches : eligible;
      el('candidates').replaceChildren(new Option('请选择原文段落', ''), ...candidates.map(i =>
        new Option('第 ' + (i+1) + ' 段 · ' + raw[i].slice(0,64), String(i))));
      el('review').hidden = false;
      status('「' + ch.name + '」的正文已变化或有重复段落，请核对原文和段号。');
      return false;
    });
    if (opened) {
      select(r.paragraph, true);
      status('已回到停读段，可开始朗读。');
    }
  };
  el('candidates').onchange = () => {
    const value = el('candidates').value;
    el('context').textContent = value && review ? contextText(contextAt(Number(value), review.raw)) : '';
  };
  el('confirm').onclick = async () => {
    const value = el('candidates').value;
    if (!review || !value) { status('请选择要定位的段落。'); return; }
    const selected = review, i = Number(value);
    const opened = await load(selected.url, (ch, raw) => {
      if (ch.revision !== selected.revision || raw[i] !== selected.raw[i])
        throw Error('核对期间原文又有变动，请重新打开停读段。');
      return true;
    });
    if (!opened) return;
    abandonReview();
    select(i, true);
    remember();
    status('已确认停读段，可开始朗读。');
  };
  trigger.onclick = () => {
    if (!synth) {
      try {
        synth = window.speechSynthesis;
        synth?.addEventListener('voiceschanged', () => { if (dialog.open) refreshVoices(false); });
      } catch { synth = null; }
    }
    cancelUtterance();
    clearTimer();
    mode = 'idle';
    sample = null;
    el('sample-status').textContent = '';
    currentVisible();
    remoteChoice = null;
    if ([...el('rate').options].some(o => o.value === settings.rate)) el('rate').value = settings.rate;
    abandonReview();
    el('restore').hidden = !record();
    refreshVoices(true);
    status('');
    dialog.showModal();
    if (publication()) prepareMaterial().then(ready => { if (ready && dialog.open) currentVisible(); });
  };
  el('material-retry').onclick = async () => {
    if (await prepareMaterial() && dialog.open) currentVisible();
  };
  for (const input of options) input.onchange = () => {
    settings[input.dataset.role] = input.checked;
    saveSettings();
    stop('');
    if (textAt(paragraph).trim()) {
      status('已更新朗读内容，可从当前段继续。');
      paint();
    } else if (paragraph >= 0) {
      const next = findText(paragraph + 1, 1);
      select(next >= 0 ? next : findText(paragraph - 1, -1), true);
    } else currentVisible();
  };
  el('play').onclick = () => {
    if (expired()) return;
    if (mode === 'playing') {
      mode = 'pausing';
      status('正在暂停…');
      paint();
      const u = utterance;
      const fallback = () => {
        if (utterance !== u || mode !== 'pausing') return;
        cancelUtterance();
        mode = 'paused';
        status('已暂停');
        paint();
      };
      // Some engines pause at the next word boundary; others never acknowledge it.
      startup = setTimeout(fallback, 1200);
      try {
        synth.pause();
        if (synth.paused) u.onpause();
      } catch { fallback(); }
    } else if (mode === 'paused' && utterance) {
      mode = 'resuming';
      status('正在等待语音引擎继续。');
      paint();
      const u = utterance;
      startup = setTimeout(() => {
        if (u === utterance && mode === 'resuming') stop('语音引擎未能继续，请重新开始朗读。');
      }, 8000);
      try {
        synth.resume();
        if (synth.speaking && !synth.paused) u.onresume();
      } catch { stop('系统语音引擎无法继续朗读。'); }
    } else if (mode === 'idle' || mode === 'paused') {
      place(paragraph);
      speak();
    }
  };
  el('stop').onclick = () => stop('朗读已停止。');
  el('close').onclick = () => dialog.close();
  el('prev').onclick = () => advance(-1, mode === 'playing' || mode === 'starting');
  el('next').onclick = () => advance(1, mode === 'playing' || mode === 'starting');
  el('voice').onchange = () => {
    remoteChoice = el('voice').value;
    refreshVoices(false);
    if (voice()?.localService) { settings.voice = voiceKey(voice()); saveSettings(); }
    if (mode !== 'idle') stop('声音已更改，可重新开始朗读。');
  };
  el('rate').onchange = () => {
    settings.rate = el('rate').value;
    saveSettings();
    if (mode === 'paused') cancelUtterance();
    if (mode === 'playing' || mode === 'starting') { cancelUtterance(); speak(); }
  };
  el('timer').onclick = () => {
    clearTimer();
    const duration = Number(el('minutes').value) * 60000;
    deadline = Date.now() + duration;
    timer = setTimeout(expired, duration);
    el('deadline').textContent = '将在 ' + new Date(deadline).toLocaleTimeString() + ' 停止';
    el('cancel-timer').hidden = false;
    paint();
  };
  el('cancel-timer').onclick = () => { clearTimer(); el('deadline').textContent = '睡眠定时已取消。'; paint(); };
  dialog.addEventListener('beforetoggle', e => {
    if (e.newState === 'closed') { abandonReview(); stop('朗读已停止。'); }
  });
  dialog.addEventListener('close', () => {
    if (!dialog.open) { readingRequest?.abort(); abandonReview(); stop('朗读已停止。'); }
  });
  const background = () => { if (dialog.open) stop('阅读器已离开前台，朗读已停止。'); };
  window.addEventListener('blur', background);
  window.addEventListener('pagehide', background);
  document.addEventListener('visibilitychange', () => { if (document.hidden) background(); });
  window.addEventListener('offline', () => {
    if (mode !== 'idle' && !voice()?.localService) stop('当前离线，联网声音已停止。');
  });
  return {interrupt, rendered() {
    if (!dialog.open || (mode === 'loading' && expectedUrl === chapter()?.url)) return;
    if (mode !== 'idle' || deadline || review) interrupt();
    currentVisible();
    if (publication()) prepareMaterial().then(ready => { if (ready && dialog.open) currentVisible(); });
  }};
}
