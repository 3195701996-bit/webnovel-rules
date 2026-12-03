(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search), key = params.get('key'), url = params.get('chapter_url');
  const api = '/api/books/' + encodeURIComponent(key) + '/audio-pair?' + new URLSearchParams({chapter_url:url});
  const audio = $('audio'), tracks = $('tracks'), paragraph = $('paragraph');
  let page, shelf = [], cues = [], active = -1, token = '', busy = false, frame = 0;
  let pairedPlayback = false;
  const buttons = new Map();
  const tell = text => { $('message').textContent = text; };
  async function request(path, method = 'GET', data) {
    const opts = {method, cache:'no-store'};
    if (data instanceof FormData) opts.body = data;
    else if (data !== undefined) {
      opts.headers = {'Content-Type':'application/json'};
      opts.body = JSON.stringify(data);
    }
    const response = await fetch(path, opts), obj = await response.json();
    if (!response.ok) throw Error(obj.error || '请求失败，请重试');
    return obj;
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    try { await action(); } catch (e) { tell(e.message); } finally { busy = false; }
  }
  const review = audioAlignmentReview({
    model: () => page, track: () => shelf.find(t => t.id === tracks.value), audio, report:tell, run,
    startPreview: () => { pairedPlayback = false; },
    generate: (start_ms, end_ms) => request(api.replace('/audio-pair?', '/audio-pair/draft?'), 'POST',
      {edition:page.edition, revision:page.revision, track_id:tracks.value, start_ms, end_ms}),
    apply: async rows => {
      const updated = new Set(rows.map(row => row.paragraph));
      const combined = [...cues.filter(row => !updated.has(row.paragraph)), ...rows].sort((a,b) => a.start_ms-b.start_ms);
      await save({cues:combined, reviewed_draft:true});
      tell('已保存核对后的配对，可撤销本次修改。');
    },
    undo: async () => {
      audio.pause();
      draw(await request(api, 'PATCH', {action:'undo_draft', edition:page.edition, version:page.version}));
      tell('已恢复应用草稿前的配对。');
    }
  });
  const fmt = ms => (ms / 1000).toFixed(3) + ' 秒';
  const selected = () => Number(paragraph.value);
  function times() {
    const cue = cues.find(c => c.paragraph === selected());
    $('start').value = cue?.start_ms ?? '';
    $('end').value = cue?.end_ms ?? '';
  }
  function paint() {
    const byParagraph = new Map(cues.map(c => [c.paragraph, c]));
    for (const [p, button] of buttons) {
      const cue = byParagraph.get(p);
      button.lastChild.textContent = cue ? fmt(cue.start_ms) + ' – ' + fmt(cue.end_ms) : '';
    }
    for (const id of ['prev','play','next']) $(id).disabled = !cues.length;
    times(); tick();
  }
  function tick() {
    const now = audio.currentTime * 1000;
    if (pairedPlayback && !audio.paused && cues.length && now >= cues[cues.length - 1].end_ms) {
      pairedPlayback = false; audio.pause();
    }
    let lo = 0, hi = cues.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (cues[mid].end_ms <= now) lo = mid + 1;
      else hi = mid;
    }
    const p = cues[lo] && cues[lo].start_ms <= now ? cues[lo].paragraph : -1;
    if (active !== p) {
      buttons.get(active)?.removeAttribute('aria-current');
      active = p;
      const button = buttons.get(p);
      if (button) {
        button.setAttribute('aria-current','location');
        if (!audio.paused && !review.previewing() && !$('edit').open) button.scrollIntoView({block:'nearest'});
      }
    }
    $('play').textContent = audio.paused ? '播放配对' : '暂停播放';
  }
  function animate() {
    cancelAnimationFrame(frame); tick();
    if (!audio.paused) frame = requestAnimationFrame(animate);
  }
  for (const e of ['playing','pause','ended','seeked','timeupdate']) audio.addEventListener(e, animate);
  // Native transport controls can start playback independently of the pairing button.
  audio.addEventListener('play', async () => {
    const previous = page;
    if (pairedPlayback || previous?.status !== 'ready' || tracks.value !== previous.pair.track_id) return;
    try {
      const latest = await request(api);
      if (page !== previous || audio.paused) return;
      if (latest.version !== previous.version || latest.revision !== previous.revision ||
          latest.edition !== previous.edition || latest.status !== 'ready') {
        audio.pause(); draw(latest); tell('正文、音轨或配对已变化，请核对后播放。');
      }
    } catch (e) { if (page === previous) { audio.pause(); tell(e.message); } }
  });
  audio.onerror = () => { if (audio.hasAttribute('src')) tell('音轨读取失败，请核对本地文件或更换音轨'); };
  document.addEventListener('visibilitychange', () => { if (document.hidden) audio.pause(); });
  window.addEventListener('pagehide', () => audio.pause());
  function selectTrack(id) {
    review.clear();
    pairedPlayback = false; audio.pause();
    if (id) audio.src = '/api/audiobooks/' + encodeURIComponent(id) + '/audio';
    else audio.removeAttribute('src');
    audio.load();
    cues = page.status === 'ready' && page.pair.track_id === id ? [...page.pair.cues] : [];
    paint();
  }
  function draw(model, prefer) {
    page = model; active = -1;
    $('chapter').textContent = page.book_name + ' · 第 ' + page.index + ' 章 · ' + page.name;
    const back = $('back');
    back.href = '/reader/' + encodeURIComponent(key) + '?' + new URLSearchParams({ch:page.index, chapter_url:url});
    back.hidden = params.get('mobile') === '1';
    tracks.replaceChildren(new Option('选择已导入的音轨',''));
    for (const b of shelf) tracks.add(new Option(b.title + ' · ' + b.filename, b.id));
    tracks.value = prefer || page.pair?.track_id || shelf[0]?.id || '';
    paragraph.replaceChildren(); buttons.clear(); $('lines').replaceChildren();
    for (const {paragraph:p,text} of page.paragraphs) {
      paragraph.add(new Option((p + 1) + ' · ' + text.slice(0,60), String(p)));
      const li = document.createElement('li'), button = document.createElement('button');
      li.value = p + 1; button.append(document.createTextNode(text), document.createElement('small'));
      button.onclick = () => {
        paragraph.value = String(p); times();
        const cue = cues.find(c => c.paragraph === p);
        if (cue) jump(cue); else { $('edit').open = true; $('paragraph').focus(); }
      };
      li.append(button); $('lines').append(li); buttons.set(p,button);
    }
    $('workspace').hidden = false; $('remove').hidden = !page.pair;
    $('edit').open = page.status !== 'ready';
    selectTrack(tracks.value);
    tell(({unpaired:'本章尚未配对。',ready:'已载入本章配对。',text_conflict:'原文版次已变化，请重新标时或撤销旧配对。',
           missing_track:'已配对的音轨缺失，请选择其他音轨。'})[page.status]);
  }
  async function load() {
    audio.pause();
    const [model, library] = await Promise.all([request(api),request('/api/audiobooks')]);
    shelf = library.books; draw(model);
  }
  function jump(cue) {
    review.stopPreview();
    paragraph.value = String(cue.paragraph); times(); audio.currentTime = cue.start_ms / 1000; tick();
  }
  $('prev').onclick = () => {
    const index = cues.findIndex(c => c.paragraph === active);
    const before = [...cues].reverse().find(c => c.end_ms <= audio.currentTime * 1000);
    jump(index >= 0 ? cues[Math.max(0, index - 1)] : before || cues[0]);
  };
  $('next').onclick = () => { const ms = Math.round(audio.currentTime*1000); jump(cues.find(c => c.start_ms > ms + 1) || cues.at(-1)); };
  $('play').onclick = () => run(async () => {
    if (!audio.paused) { audio.pause(); return; }
    const latest = await request(api);
    if (page.edition !== latest.edition || page.revision !== latest.revision || page.version !== latest.version || page.status !== latest.status) {
      draw(latest); throw Error('正文或配对已变化，请核对后播放');
    }
    if (active < 0) jump(cues.find(c => c.start_ms >= audio.currentTime*1000) || cues[0]);
    pairedPlayback = true;
    await audio.play();
  });
  tracks.onchange = () => { selectTrack(tracks.value); tell('核对所选音轨和段落后保存配对。'); };
  paragraph.onchange = times;
  $('mark-start').onclick = () => { $('start').value = Math.round(audio.currentTime*1000); };
  $('mark-end').onclick = () => { $('end').value = Math.round(audio.currentTime*1000); };
  $('mark').onclick = () => {
    const p = selected(), start = $('start').valueAsNumber, end = $('end').valueAsNumber;
    const track = shelf.find(t => t.id === tracks.value);
    if (!track || !Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start || end > track.duration_ms)
      return tell('请选择音轨并填写有效的起止毫秒。');
    if (cues.some(c => c.paragraph !== p && start < c.end_ms && end > c.start_ms)) return tell('时间段与另一段重叠。');
    const row = page.paragraphs.find(r => r.paragraph === p);
    if (!row) return tell('本章没有可配对的正文段落。');
    cues = [...cues.filter(c => c.paragraph !== p), {...row,start_ms:start,end_ms:end}].sort((a,b) => a.start_ms-b.start_ms);
    paint(); tell('已记下第 ' + (p+1) + ' 段，保存后生效。');
  };
  $('unmark').onclick = () => { cues = cues.filter(c => c.paragraph !== selected()); paint(); tell('已移除本段标时，保存后生效。'); };
  async function save(fields) {
    audio.pause();
    const result = await request(api, 'PUT', {edition:page.edition,revision:page.revision,version:page.version,track_id:tracks.value,...fields});
    draw(result); tell('配对已保存。');
  }
  $('save').onclick = () => run(() => save({cues}));
  $('vtt-save').onclick = () => run(() => save({vtt:$('vtt').value}));
  $('vtt-file').onchange = () => run(async () => {
    const f = $('vtt-file').files[0]; if (!f) return;
    if (f.size > 2*1024*1024) throw Error('WebVTT 超过 2 MiB');
    $('vtt').value = await f.text(); tell('已读取 WebVTT，请核对并保存。');
  });
  $('remove').onclick = () => run(async () => {
    audio.pause(); draw(await request(api, 'DELETE', {edition:page.edition,version:page.version})); tell('已撤销本章配对。');
  });
  $('upload').onchange = () => run(async () => {
    $('confirm-track').disabled = true;
    if (token) { await request('/api/audiobooks/preview/'+token,'DELETE'); token = ''; }
    const file = $('upload').files[0]; if (!file) return;
    const data = new FormData(); data.set('file',file);
    const item = await request('/api/audiobooks/preview','POST',data); token = item.token;
    $('preview').textContent = item.book.title + ' · ' + fmt(item.book.duration_ms);
    $('confirm-track').disabled = false;
  });
  $('confirm-track').onclick = () => run(async () => {
    const {book} = await request('/api/audiobooks/import','POST',{token});
    token = ''; $('confirm-track').disabled = true; $('preview').textContent = '';
    shelf = (await request('/api/audiobooks')).books; draw(page,book.id); tell('已选中音轨，请核对标时。');
  });
  $('reload').onclick = () => run(load);
  run(async () => {
    await load();
    const sourceRevision = params.get('revision');
    if (sourceRevision && sourceRevision !== page.revision) {
      $('workspace').hidden = true;
      tell('进入配对页时正文已更新。重新载入可核对新版原文。');
    }
  });
})();
