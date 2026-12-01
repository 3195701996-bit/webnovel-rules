// The media element's decoded playback clock is the only source of cue progress.
function bindPublicationNarration(key, navigate, tell, revealTarget, catalog) {
  const panel = document.getElementById('publication-narration');
  const field = name => panel.querySelector('[data-' + name + ']');
  const choice = field('cues'), play = field('play'), report = field('report');
  const store = 'publication-narration:1:' + key;
  let page, doc, cues = [], selected = -1, mark, sound, playing = false, frame = 0;
  let heard = false;
  let generation = 0, savedAt = -1, offset = 0;
  function saved() {
    if (!window.readerPrivate) try { return JSON.parse(localStorage.getItem(store)); } catch {}
    return null;
  }
  function remember(force = false) {
    const cue = cues[selected];
    if (window.readerPrivate || !heard || !cue || !sound || !Number.isFinite(sound.duration) || sound.seeking) return;
    const time = sound.currentTime;
    if (time < cue.begin || time >= (cue.end ?? sound.duration)) return;
    if (!force && Math.abs(time - savedAt) < 1) return;
    savedAt = time;
    try {
      localStorage.setItem(store, JSON.stringify({edition:page.edition, document:page.document, id:cue.id, time}));
      field('resume').hidden = true;
    } catch {}
  }
  function paint() {
    play.disabled = !cues.length;
    play.textContent = playing ? '暂停旁白' : heard ? '继续旁白' : '播放旁白';
    choice.disabled = !cues.length;
    field('cue-label').hidden = play.hidden = !cues.length;
    field('prev').hidden = !cues.length && !page?.previous_chapter_url;
    field('next').hidden = !cues.length && !page?.next_chapter_url;
    field('prev').disabled = selected <= 0 && !page?.previous_chapter_url;
    field('next').disabled = selected + 1 >= cues.length && !page?.next_chapter_url;
  }
  function pause() {
    ++generation;
    playing = false;
    cancelAnimationFrame(frame);
    sound?.pause();
    remember(true);
    paint();
  }
  function release() {
    if (!sound) return;
    const old = sound;
    sound = null; heard = false;
    old.pause(); old.removeAttribute('src'); old.load(); old.remove();
  }
  function leave(keepTrack = false) {
    pause();
    if (!keepTrack) release();
    heard = false;
    mark?.removeAttribute('data-reader-speaking');
    mark?.removeAttribute('aria-current');
    mark = null; page = doc = null; cues = []; selected = -1; offset = 0;
    choice.replaceChildren(); field('resume').hidden = field('other').hidden = true;
    field('chapters').replaceChildren(); report.textContent = '';
    paint();
  }
  function info(text) {
    report.textContent = [text, page?.skipped ? '已略过 ' + page.skipped + ' 处不可用的旁白。' : ''].filter(Boolean).join(' ');
  }
  function highlight(index) {
    mark?.removeAttribute('data-reader-speaking'); mark?.removeAttribute('aria-current');
    selected = index; choice.selectedIndex = index;
    const cue = cues[index];
    mark = cue.node;
    revealTarget(mark, doc);
    mark.setAttribute('data-reader-speaking', '');
    mark.setAttribute('aria-current', 'location');
    mark.scrollIntoView({block:'nearest', inline:'nearest', behavior:'instant'});
    info('第 ' + (index + 1) + ' / ' + cues.length + ' 段');
    paint();
  }
  function failed(message) {
    pause(); release(); offset = cues[selected]?.begin ?? 0;
    paint(); info(message);
  }
  function move(delta, autoplay) {
    const target = selected + delta;
    if (target >= 0 && target < cues.length) return select(target, autoplay);
    const chapter = delta > 0 ? page?.next_chapter_url : page?.previous_chapter_url;
    if (chapter) {
      navigate({chapter_url:chapter}, {autoplay, last:delta < 0});
    } else if (delta > 0 && selected >= 0) {
      pause(); release(); offset = cues[selected].begin;
      if (!window.readerPrivate) try { localStorage.removeItem(store); } catch {}
      paint(); info('本书旁白播放完毕。');
    }
  }
  function boundary(ended = false) {
    if (!playing || !sound || sound.seeking || !Number.isFinite(sound.duration)) return;
    const cue = cues[selected];
    if (!cue) return;
    if (ended || (cue.end !== null && sound.currentTime >= cue.end)) {
      const next = cues[selected + 1];
      if (next && next.src === cue.src && next.begin === cue.end && !sound.ended &&
          sound.currentTime < (next.end ?? sound.duration)) {
        highlight(selected + 1); savedAt = -1; remember(true);
      } else move(1, true);
    } else remember();
  }
  function followClock() {
    cancelAnimationFrame(frame);
    if (!playing) return;
    boundary();
    if (playing) frame = requestAnimationFrame(followClock);
  }
  function prepare(cue, time) {
    if (!sound || sound.src !== cue.src) {
      release();
      const media = document.createElement('audio');
      sound = media; media.preload = 'auto'; media.hidden = true;
      panel.append(media);
      media.addEventListener('loadedmetadata', () => {
        if (media !== sound) return;
        const current = cues[selected];
        if (!current) return;
        if (!Number.isFinite(media.duration) || current.begin >= media.duration ||
            current.end !== null && current.end > media.duration + .05)
          failed('旁白时间范围超出音轨，请核对原书音频。');
      });
      media.addEventListener('error', () => {
        if (media === sound) failed('音轨读取或解码失败，请核对原书音频后重试。');
      });
      for (const event of ['timeupdate','ended']) {
        media.addEventListener(event, () => { if (media === sound) boundary(event === 'ended'); });
      }
      media.src = cue.src;
    }
    if (sound.readyState >= 1 && (cue.begin >= sound.duration ||
        cue.end !== null && cue.end > sound.duration + .05)) throw Error('旁白时间范围超出音轨。');
    sound.currentTime = time;
  }
  async function start() {
    if (selected < 0) return;
    if (document.hidden) { pause(); info('已暂停'); return; }
    const ticket = ++generation;
    try {
      if (!sound) prepare(cues[selected], offset);
      playing = true; paint();
      await sound.play();
      if (ticket === generation) { heard = true; info('正在播放第 ' + (selected + 1) + ' 段'); followClock(); }
    } catch (error) {
      if (ticket === generation) failed(error.name === 'NotAllowedError' ?
        '浏览器尚未允许播放，请按「播放旁白」。' : '无法播放这段音轨，请核对原书音频后重试。');
    }
  }
  function select(index, autoplay, time = cues[index].begin) {
    pause(); heard = false; highlight(index); savedAt = -1; offset = time;
    try {
      prepare(cues[index], time);
      if (autoplay) start();
    } catch (error) { failed(error.message); }
  }
  async function attach(data, documentNode, signal, intent = {}) {
    try {
      const query = new URLSearchParams({document:data.document});
      const result = await requestJSON('/api/books/' + encodeURIComponent(key) + '/narration?' + query,
        {cache:'no-store', signal});
      if (signal.aborted) return;
      if (result.document !== data.document || !result.edition || !Array.isArray(result.cues))
        throw Error('旁白与当前原书版本不符。');
      doc = documentNode;
      page = result;
      for (const cue of result.cues) {
        const node = cue.anchor === '' ? doc.body : doc.getElementById(cue.anchor);
        const url = new URL(cue.src, location.href);
        if (!node || !cue.id || !cue.src || url.origin !== location.origin ||
            !Number.isFinite(cue.begin) || cue.begin < 0 ||
            !(cue.end === null || Number.isFinite(cue.end) && cue.end > cue.begin))
          throw Error('旁白目标或音频时间已失效，请核对原书后重试。');
        cues.push({...cue, src:url.href, node});
        choice.add(new Option((cues.length) + ' · ' + cue.text, cue.id));
      }
      const style = doc.createElement('style');
      style.textContent = '[data-reader-speaking]{outline:3px solid #165b77!important;outline-offset:2px!important}' +
        '[data-reader-speaking],[data-reader-speaking] *{background-color:#ffec98!important;color:#201804!important}' +
        '@media(forced-colors:active){[data-reader-speaking]{outline-color:Highlight!important}}';
      doc.head.append(style);
      const old = intent.resume || saved();
      const prior = old?.edition === page.edition && old.document === page.document
        ? cues.findIndex(c => c.id === old.id) : -1;
      const resumeHere = prior >= 0 && !intent.autoplay && !intent.last &&
        (intent.resume || cues[prior].chapter_url === data.chapter_url);
      field('resume').hidden = !(old?.edition === page.edition && !resumeHere &&
        (old.document !== page.document || prior >= 0));
      if (cues.length) {
        let index = intent.last ? cues.length - 1 : Math.max(0, cues.findIndex(c => c.chapter_url === data.chapter_url));
        if (resumeHere) index = prior;
        const cue = cues[index];
        const time = resumeHere && Number.isFinite(old.time) && old.time >= cue.begin && old.time < (cue.end ?? Infinity)
          ? old.time : cue.begin;
        select(index, !!intent.autoplay, time);
      } else {
        release();
        const chapters = field('chapters');
        for (const ch of catalog()) {
          if (ch.downloaded && ch.url && ch.url !== data.chapter_url)
            chapters.add(new Option(ch.index + ' · ' + ch.name, ch.url));
        }
        field('other').hidden = !chapters.length;
        paint(); info('这部分没有可播放的同步旁白。');
      }
    } catch (error) {
      if (signal.aborted) return;
      leave();
      tell(error.message || '无法读取原书旁白。', () => navigate({document:data.document}, intent));
    }
  }
  function clicked(event) {
    if (event.target.closest('a') || !doc) return false;
    for (let node = event.target; node && node !== doc.documentElement; node = node.parentElement) {
      const index = cues.findIndex(c => c.node === node);
      if (index >= 0) { event.preventDefault(); select(index, true); return true; }
    }
    return false;
  }
  choice.onchange = () => select(choice.selectedIndex, playing);
  field('check').onclick = () => navigate({chapter_url:field('chapters').value}, {});
  field('prev').onclick = () => move(-1, playing);
  field('next').onclick = () => move(1, playing);
  play.onclick = () => { if (playing) { pause(); info('已暂停'); } else start(); };
  field('resume').onclick = () => {
    const old = saved();
    if (old?.edition === page?.edition) navigate({document:old.document}, {resume:old});
  };
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && playing) { pause(); info('已暂停'); }
  });
  window.addEventListener('pagehide', () => { if (sound) pause(); });
  return {attach, clicked, leave, panel};
}
