(() => {
  const el = id => document.getElementById(id);
  let audio = el('audio');
  const slider = el('time'), speed = el('speed');
  const base = '/api/audiobooks/' + encodeURIComponent(el('shell-main').dataset.key);
  const writer = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,'0')).join('');
  let book, ready = false, restoring = false, engaged = false, conflict = false, dragging = false;
  let sequence = 0, lastWrite = 0, lastSent = '', active = -1;
  let starting = false, claimingResume = false, visit = 0, manualStart = false, pauseFlag, pendingWrite;
  const rewind = el('rewind');
  try { rewind.value = localStorage.getItem('audioRewindMs') || '0'; } catch (_) {}
  rewind.onchange = () => { try { localStorage.setItem('audioRewindMs', rewind.value); } catch (_) {} };
  const say = text => { el('message').textContent = text; };
  const pos = () => Math.max(0, Math.min(book.duration_ms, Math.round(audio.currentTime * 1000)));
  const signature = () => [pos(), audio.playbackRate, pauseFlag].join('/');

  function draw(ms) {
    slider.value = ms;
    el('clock').textContent = window.audioBookTime(ms, audio.paused) + ' / ' + window.audioBookTime(book.duration_ms);
    slider.setAttribute('aria-valuetext', window.audioBookTime(ms, true));
    const idx = (book.navigation || book.chapters).findLastIndex(c => c.start_ms <= ms);
    if (idx !== active) {
      if (active >= 0) el('chapters').children[active]?.firstChild.removeAttribute('aria-current');
      if (idx >= 0) el('chapters').children[idx].firstChild.setAttribute('aria-current','true');
      active = idx;
    }
  }

  function save(force = false, leaving = false) {
    if (!ready || !engaged || conflict || restoring || claimingResume || (audio.seeking && !leaving)) return;
    const sig = signature();
    if (sig === lastSent && !force) return;
    const seq = ++sequence;
    const payload = {revision:book.revision, position_ms:pos(), speed:audio.playbackRate, writer, sequence:seq};
    if (pauseFlag !== undefined) payload.paused = pauseFlag;
    lastWrite = performance.now(); lastSent = sig;
    pendingWrite = sendProgress(payload, seq);
    return pendingWrite;
  }

  async function sendProgress(payload, seq) {
    try {
      const res = await fetch(base + '/progress', {method:'POST',keepalive:true,
        headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const data = await res.json();
      if (res.status === 409) {
        if (seq !== sequence) return;
        conflict = true;
        audio.pause();
        el('transport').disabled = true; el('reload').hidden = false; el('retry').hidden = true;
        say(data.error);
        return;
      }
      if (!res.ok) throw Error(data.error || 'HTTP ' + res.status);
      book.revision = Math.max(book.revision, data.book.revision);
      if (seq === sequence) {
        el('retry').hidden = true;
        say('已保存续听位置 ' + window.audioBookTime(payload.position_ms, true));
      }
    } catch (e) {
      if (seq !== sequence) return;
      lastSent = ''; el('retry').hidden = false; say('续听位置尚未保存：' + e.message);
    }
  }

  function seek(ms) {
    if (!ready || conflict) return;
    manualStart = audio.paused; pauseFlag = false; visit++;
    engaged = true; dragging = false;
    audio.currentTime = Math.min(audio.duration, Math.max(0,ms/1000));
  }
  function restored() {
    restoring = false; ready = true; engaged = false;
    el('transport').disabled = false; el('chapters').inert = false;
    lastSent = signature();
    draw(pos()); say('可从 ' + window.audioBookTime(pos(), true) + ' 开始收听');
  }
  function position() {
    if (!Number.isFinite(audio.duration) || audio.duration <= 0) return;
    restoring = true; engaged = false; lastSent = '';
    const start = Math.min(audio.duration, book.position_ms/1000);
    audio.playbackRate = book.speed;
    if (Math.abs(audio.currentTime - start) > .0005) audio.currentTime = start;
    else restored();
  }
  async function load() {
    visit++; manualStart = false; pauseFlag = undefined;
    ready = false; restoring = true; engaged = false; conflict = false; dragging = false; sequence++;
    audio.pause();
    el('transport').disabled = true; el('chapters').inert = true; el('retry').hidden = el('reload').hidden = true;
    try {
      const res = await fetch(base, {cache:'no-store'});
      const data = await res.json();
      if (!res.ok) throw Error(data.error || 'HTTP ' + res.status);
      book = data.book;
      el('work-title').textContent = book.title;
      document.title = book.title + ' · 有声书';
      el('edition').textContent = book.filename + ' · ' + book.format.toUpperCase() + ' · 版本 ' + book.id.slice(0,10);
      slider.max = book.duration_ms;
      if (![...speed.options].some(o => Number(o.value) === book.speed)) speed.add(new Option(book.speed + '×',book.speed));
      speed.value = String(book.speed);
      el('chapters').replaceChildren(); active = -1;
      el('chapter-info').textContent = book.chapters.length ? book.chapters.length + ' 章' : '此音频没有内嵌章标。';
      for (const c of book.navigation || book.chapters) {
        const li = document.createElement('li'), button = document.createElement('button');
        button.className = 'btn'; button.textContent = c.title + ' · ' + window.audioBookTime(c.start_ms || 0, true);
        if (c.level) {
          li.style.marginInlineStart = (c.level - 1) * .8 + 'rem';
          button.setAttribute('aria-label', c.level + ' 级 · ' + c.breadcrumb + (c.error ? ' · ' + c.error : ' · ' + window.audioBookTime(c.start_ms, true)));
        }
        if (c.error) { button.disabled = true; button.textContent = c.title + ' · ' + c.error; }
        else button.onclick = () => seek(c.start_ms);
        li.append(button); el('chapters').append(li);
      }
      if (book.format === 'daisy' && !(audio instanceof DaisyAudio)) {
        audio = new DaisyAudio(audio, book, base);
        bindAudio();
        audio.load();
      } else if (audio.readyState >= 1 && !audio.error) position();
      else if (book.format === 'daisy') audio.load();
      else { audio.src = base + '/audio'; audio.load(); }
    } catch (e) { say('无法打开有声书：' + e.message); el('reload').hidden = false; }
  }
  el('play').onclick = async () => {
    if (!audio.paused) { audio.pause(); return; }
    if (starting || !ready || conflict) return;
    const current = visit;
    const stoppedAt = pos();
    starting = true;
    try {
      if (!manualStart && Number(rewind.value) > 0 && !audio.ended) {
        // Keep a manual seek or speed change from racing the revision claim.
        claimingResume = true;
        el('transport').disabled = true;
        el('chapters').inert = true;
        await pendingWrite;
        if (current !== visit || conflict) return;
        if (!el('retry').hidden) { say('请先重试保存当前停点'); return; }
        const res = await fetch(base + '/resume', {method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({revision:book.revision, limit_ms:Number(rewind.value)})});
        const data = await res.json();
        if (current !== visit) return;
        if (res.status === 409) {
          conflict = true; el('transport').disabled = true; el('reload').hidden = false;
          say(data.error); return;
        }
        if (!res.ok) throw Error(data.error || 'HTTP ' + res.status);
        book.revision = data.book.revision;
        if (data.start_ms !== pos()) audio.currentTime = data.start_ms / 1000;
      }
      engaged = true; pauseFlag = false; manualStart = false;
      await audio.play();
    }
    catch (e) {
      if (current !== visit) return;
      if (claimingResume && audio.paused) {
        engaged = false;
        if (pos() !== stoppedAt) audio.currentTime = stoppedAt / 1000;
      }
      say('无法播放本地音频：' + e.message);
    }
    finally {
      if (claimingResume) {
        claimingResume = false;
        el('transport').disabled = !ready || conflict;
        el('chapters').inert = false;
      }
      starting = false;
    }
  };
  function bindAudio() {
    audio.onplaying = () => { el('play').textContent = '暂停'; say('正在播放'); };
    audio.onpause = () => {
      el('play').textContent = '播放';
      if (ready && !dragging) draw(pos());
      if (ready && engaged && !audio.ended && !manualStart) pauseFlag = true;
      save();
    };
    audio.onended = () => { el('play').textContent = '播放'; save(); };
    audio.onerror = () => {
      ready = false; el('transport').disabled = true; el('reload').hidden = false;
      say('无法解码或读取本地音频，请检查文件后重新载入。');
    };
    audio.onloadedmetadata = position;
    audio.onseeked = () => {
      if (restoring) restored();
      else if (ready) { draw(pos()); save(); }
    };
    audio.ontimeupdate = () => {
      if (!ready || dragging || restoring || audio.seeking) return;
      draw(pos());
      if (!audio.paused && performance.now()-lastWrite >= 4000) save();
    };
  }
  bindAudio();
  slider.oninput = () => { dragging = true; draw(Number(slider.value)); };
  slider.onchange = () => seek(Number(slider.value));
  slider.onpointercancel = () => { dragging = false; draw(pos()); };
  slider.onkeydown = ev => {
    const dirs = {ArrowRight:1, ArrowLeft:-1, ArrowUp:1, ArrowDown:-1};
    if (Object.hasOwn(dirs, ev.key)) {
      ev.preventDefault(); seek(pos() + dirs[ev.key] * (ev.shiftKey ? 30000 : 5000));
    }
  };
  speed.onchange = () => { engaged = true; audio.playbackRate = Number(speed.value); save(); };
  el('retry').onclick = () => save(true);
  el('reload').onclick = load;
  document.addEventListener('visibilitychange', () => { if (document.hidden) save(); });
  window.addEventListener('pagehide', () => {
    visit++;
    if (!audio.paused && !audio.ended) pauseFlag = true;
    audio.pause(); save(false,true);
  });
  window.addEventListener('pageshow', ev => { if (ev.persisted) load(); });
  load();
})();
