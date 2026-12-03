// This dialog inspects the current rendered bitmap. Opening or stepping never seeks a reader page.
(() => {
  const dialog = document.getElementById('manga-dialogue');
  const $ = sel => dialog.querySelector(sel);
  const view = $('canvas'), language = $('[data-language]'), position = $('[data-position]');
  const text = $('[data-text]'), status = $('[role=status]'), play = $('[data-play]');
  const prev = $('[data-prev]'), next = $('[data-next]'), retry = $('[data-retry]');
  const overview = $('[data-overview]');
  const synth = window.speechSynthesis;
  let page, items = [], index = 0, request, utterance, speaking = false, fullPage = false;
  function voice() {
    const lang = language.value.split('-')[0];
    return synth?.getVoices().find(v => v.localService && v.lang.split(/[-_]/)[0] === lang);
  }
  const originalView = $('[data-original]'), translationView = $('[data-translation]');
  function closeTranslation() {
    translationView.querySelector('iframe')?.remove();
    translationView.hidden = true; originalView.hidden = false; language.disabled = false;
  }
  $('[data-back]').onclick = closeTranslation;
  $('[data-translate]').onclick = () => {
    if (!page?.pixels || !items.length) return;
    stop();
    const frame = document.createElement('iframe');
    frame.title = '本页画内翻译'; frame.src = '/static/manga-translation/index.html';
    language.disabled = true; originalView.hidden = true; translationView.hidden = false;
    translationView.append(frame);
  };
  window.addEventListener('message', async event => {
    const frame = translationView.querySelector('iframe'), here = page;
    if (!frame || event.source !== frame.contentWindow || event.origin !== location.origin ||
        event.data?.type !== 'dialogue-ready' || !here?.pixels) return;
    const image = await createImageBitmap(here.pixels);
    if (page !== here || !frame.isConnected || !dialog.open) { image.close(); return; }
    frame.contentWindow.postMessage({type:'dialogue-page', image, items, number:here.number,
      source:language.value === 'en' ? 'en' : 'zh'}, location.origin, [image]);
  });
  function buttons() {
    $('[data-translate]').disabled = !items.length || !['en','zh','zh-vert'].includes(language.value);
    prev.disabled = index === 0; next.disabled = index + 1 >= items.length;
    play.disabled = !items.length || !voice(); play.textContent = speaking ? '停止朗读' : '从此朗读';
    play.title = voice() ? '' : '需系统提供所选语言的本机声音';
  }
  function stop() {
    const active = utterance; utterance = null; speaking = false;
    if (active) synth.cancel();
    buttons();
  }
  function draw() {
    const line = items[index], ctx = view.getContext('2d');
    if (page?.pixels) {
      const {pixels} = page, w = pixels.width, h = pixels.height;
      let left=0, top=0, cw=w, ch=h;
      if (line && !fullPage) {
        cw=Math.min(w,Math.max(w*.24,w*line.w*1.55));
        ch=Math.min(h,Math.max(h*.13,h*line.h*2.4));
        left=Math.max(0,Math.min(w-cw,(line.x+line.w/2)*w-cw/2));
        top=Math.max(0,Math.min(h-ch,(line.y+line.h/2)*h-ch/2));
      }
      view.width=Math.ceil(cw); view.height=Math.ceil(ch);
      ctx.drawImage(pixels,left,top,cw,ch,0,0,cw,ch);
      if (line) {
        for (const [stroke,width] of [['#17202b',5],['#ffd447',2]]) {
          ctx.strokeStyle=stroke; ctx.lineWidth=width;
          ctx.strokeRect(line.x*w-left-2,line.y*h-top-2,line.w*w+4,line.h*h+4);
        }
      }
    }
    overview.hidden = !line;
    overview.textContent = fullPage ? '放大对白' : '查看整页';
    position.textContent = page ? '原第 ' + page.number + ' 页' + (line ? ' · 对白 '+(index+1)+' / '+items.length : '') : '';
    text.textContent = line?.text || ''; buttons();
  }
  function say() {
    const v = voice();
    if (!v) { stop(); status.textContent = '没有匹配的本机声音，仍可逐处查看。'; return; }
    const u = new SpeechSynthesisUtterance(items[index].text);
    utterance = u; u.voice = v; u.lang = v.lang;
    u.onstart = () => { if (utterance === u) status.textContent = '正在朗读第 '+(index+1)+' 处'; };
    u.onend = () => {
      if (utterance !== u) return;
      utterance = null;
      if (index+1 === items.length) { stop(); status.textContent = '本页朗读完毕'; }
      else { index++; draw(); say(); }
    };
    u.onerror = () => { if (utterance === u) { stop(); status.textContent = '系统朗读中断，可重新开始。'; } };
    try { synth.speak(u); }
    catch { stop(); status.textContent = '系统声音不可用，仍可逐处查看。'; }
  }
  function move(delta) {
    if (!items[index+delta]) return;
    stop(); index += delta; draw(); status.textContent = '';
  }
  async function detect() {
    stop(); request?.abort(); items = []; index = 0; draw(); retry.hidden = true;
    if (!page?.pixels) { status.textContent = '当前页没有可读取的图像，请返回原页。'; return; }
    const controller = request = new AbortController(), here = page;
    status.textContent = '正在识别本页对白…';
    const timer = setTimeout(() => controller.abort(), 22000);
    try {
      let blob = await new Promise(resolve => here.pixels.toBlob(resolve,'image/png'));
      if (blob && blob.size > 4194304) blob = await new Promise(resolve => here.pixels.toBlob(resolve,'image/jpeg',.95));
      if (!blob || blob.size > 4194304) throw Error('图像超出识别范围');
      const res = await fetch('/api/manga/dialogue?lang='+language.value+'&direction='+here.direction,
        {method:'POST',body:blob,signal:controller.signal,headers:{'Content-Type':blob.type}});
      const data = await res.json();
      if (!res.ok || !data.ok) throw Error(data.error || '识别失败');
      if (request !== controller || page !== here) return;
      items = data.items; draw();
      status.textContent = !items.length ? '未识别到可读对白。' : voice() ? '' : '未找到所选语言的本机声音，仍可逐处查看。';
    } catch (e) {
      if (request === controller && page === here) { status.textContent = e.name === 'AbortError' ? '本页识别超时' : e.message; retry.hidden = false; }
    } finally { clearTimeout(timer); }
  }
  document.getElementById('dialogue-open').onclick = () => {
    const slot = settings.mode === 'scroll' ? currentPage()-1 : _pageIdx;
    const img = document.getElementById('manga-page-'+slot);
    page = {number:window._curImgs?.pageNumbers?.[slot] ?? slot+1,direction:window._curImgs?.rtl ? 'rtl' : 'ltr'};
    const original = page; fullPage = false;
    toggleSettings(); dialog.showModal(); view.width=1; view.height=1;
    if (!loading && _curChId && chapters[chIdx]?.id === _curChId && img?.complete && img.naturalWidth) {
      const scale = Math.min(1,2048/Math.max(img.naturalWidth,img.naturalHeight));
      const pixels = document.createElement('canvas');
      pixels.width=Math.max(1,Math.round(img.naturalWidth*scale)); pixels.height=Math.max(1,Math.round(img.naturalHeight*scale));
      const ctx=pixels.getContext('2d'); ctx.fillStyle='#fff'; ctx.fillRect(0,0,pixels.width,pixels.height); ctx.drawImage(img,0,0,pixels.width,pixels.height);
      original.pixels=pixels;
    }
    detect();
  };
  overview.onclick = () => { fullPage = !fullPage; draw(); };
  language.onchange = detect; retry.onclick = detect;
  prev.onclick = () => move(-1); next.onclick = () => move(1);
  play.onclick = () => { if (speaking) { stop(); status.textContent = '已停止朗读'; } else { speaking = true; buttons(); say(); } };
  $('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { request?.abort(); request=null; page=null; closeTranslation(); stop(); view.width=1; });
  const leave = () => { if (dialog.open) dialog.close(); };
  window.addEventListener('pagehide', leave);
  document.addEventListener('visibilitychange', () => { if (document.hidden && speaking) { stop(); status.textContent='已停止朗读'; } });
  synth?.addEventListener('voiceschanged', buttons);
})();
