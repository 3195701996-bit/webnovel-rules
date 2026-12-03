// An authored language selection belongs to this reading session, across pages.
const publisherDialogue = (() => {
  const select = document.getElementById('publisher-language');
  const transcript = document.getElementById('publisher-transcript');
  const full = {x:0, y:0, w:1, h:1};
  let language = '', active = null, overlay = null;
  select.onchange = () => { language = select.value; if (active) draw(...active); };
  function region(box) {
    return box && [box.x, box.y, box.w, box.h].every(Number.isFinite) &&
      box.x >= 0 && box.y >= 0 && box.w > 0 && box.h > 0 &&
      box.x + box.w <= 1.000001 && box.y + box.h <= 1.000001 &&
      Array.isArray(box.points) && box.points.length >= 3 && box.points.length <= 48 &&
      box.points.every(p => Array.isArray(p) && p.length === 2 && p.every(v => Number.isFinite(v) && v >= 0 && v <= 1));
  }
  function frames(page) {
    const boxes = page?.frames;
    return Array.isArray(boxes) && boxes.length <= 64 && boxes.every(region) ? boxes : [];
  }
  function polygon(points, box) {
    return 'polygon('+points.map(([x,y]) => (100*(x-box.x)/box.w)+'% '+(100*(y-box.y)/box.h)+'%').join(',')+')';
  }
  function clear() {
    overlay?.remove(); overlay = null;
    if (active) active[0].img.style.clipPath = '';
    active = null; select.parentElement.hidden = true;
    transcript.textContent = ''; transcript.hidden = true;
  }
  function attach(book) {
    select.parentElement.hidden = false;
    select.replaceChildren(new Option('原图', ''));
    for (const lang of Array.isArray(book.languages) ? book.languages.slice(0,32) : []) {
      if (typeof lang === 'string' && /^[a-z0-9-]{1,63}$/i.test(lang)) select.add(new Option(lang, lang));
    }
    select.value = language;
    if (select.selectedIndex < 0) select.value = '';
  }
  function draw(here, frame) {
    active = [here, frame];
    here.img.style.clipPath = frame?.points ? polygon(frame.points, full) : '';
    overlay?.remove(); overlay = null;
    const lang = select.value, lines = [];
    if (lang) {
      const box = frame || full, view = here.view;
      const scale = Math.min(view.clientWidth / (box.w * here.img.naturalWidth),
                             view.clientHeight / (box.h * here.img.naturalHeight));
      const w = here.img.naturalWidth * scale, h = here.img.naturalHeight * scale;
      const rows = here.authored?.layers?.[lang];
      const areas = Array.isArray(rows) && rows.length <= 64 ? rows.filter(a => region(a) &&
        typeof a.text === 'string' && a.text.length <= 4096) : [];
      overlay = document.createElement('div');
      overlay.className = 'publisher-overlay';
      Object.assign(overlay.style, {width:(box.w*w)+'px', height:(box.h*h)+'px'});
      if (frame?.points) overlay.style.clipPath = polygon(frame.points, frame);
      overlay.setAttribute('aria-hidden','true');
      view.append(overlay);
      for (const a of areas) {
        if (a.x >= box.x + box.w || a.y >= box.y + box.h || a.x+a.w <= box.x || a.y+a.h <= box.y) continue;
        lines.push(a.text);
        if (a.overlay === false) continue;
        const area = document.createElement('div');
        area.className = 'publisher-area';
        area.lang = lang; area.dir = 'auto'; area.textContent = a.text;
        Object.assign(area.style, {
          left:((a.x-box.x)*w)+'px', top:((a.y-box.y)*h)+'px', width:(a.w*w)+'px', height:(a.h*h)+'px',
          clipPath:polygon(a.points, a), backgroundColor:a.transparent ? 'transparent' : a.bg,
          color:a.inverted ? '#fff' : '#111',
          fontSize:Math.min(24, Math.max(8, Math.sqrt(a.w*w*a.h*h/(a.text.length+1))*.8))+'px'
        });
        overlay.append(area);
      }
      if (!areas.length) lines.push('本页没有 '+lang+' 对白，显示原图。');
    }
    if (!lang && select.options.length === 1) lines.push('本书没有可用的书内对白，显示原图。');
    transcript.lang = lang; transcript.textContent = lines.join('\n'); transcript.hidden = !lines.length;
  }
  return {attach, draw, clear, frames};
})();
