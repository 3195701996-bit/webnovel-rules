import {LocalTranslator, modelPairs} from '../js/local_translation.js';

const id = key => document.getElementById(key);
const canvas = document.querySelector('canvas'), ctx = canvas.getContext('2d', {willReadFrequently:true});
const status = msg => { document.querySelector('[role=status]').textContent = msg; };
const details = document.querySelector('details'), list = document.querySelector('ol');
let page, inventory, engine, serial = 0, enabled = false, translations;
const names = {zh:'简体中文', en:'英语', fr:'法语'};

// Wrap on words where possible, with a character fallback for unbroken strings.
function wrap(text, width) {
  const rows = [];
  let current = '';
  for (const word of text.match(/\S+\s*/gu) || []) {
    if (current && ctx.measureText(current + word.trimEnd()).width > width) {
      rows.push(current.trimEnd()); current = '';
    }
    for (const letter of word) {
      if (current && ctx.measureText(current + letter).width > width) {
        rows.push(current.trimEnd()); current = '';
      }
      if (current || letter.trim()) current += letter;
    }
  }
  if (current.trim()) rows.push(current.trimEnd());
  return rows;
}

function paint(box, text) {
  const x = Math.round(box.x * canvas.width), y = Math.round(box.y * canvas.height);
  const right = Math.round((box.x + box.w) * canvas.width);
  const bottom = Math.round((box.y + box.h) * canvas.height);
  let w = right - x, h = bottom - y;
  if (w < 1 || h < 1) return;
  ctx.save();
  ctx.translate(x, y);
  // OCR rectangles can miss the last antialiased pixel of a stroke. Clean the
  // adjacent fringe on the display copy while keeping the lettering centered.
  const fringe = Math.max(1, Math.min(3, Math.ceil(Math.min(w,h) * .06)));
  ctx.fillStyle = '#fff';
  ctx.fillRect(-fringe, -fringe, w + 2*fringe, h + 2*fringe);
  ctx.beginPath(); ctx.rect(0, 0, w, h); ctx.clip();
  // Latin targets follow the long axis of a narrow, upright source column.
  if (h > 1.8 * w && id('target').value !== 'zh') {
    ctx.translate(w, 0); ctx.rotate(Math.PI / 2); [w, h] = [h, w];
  }
  ctx.fillStyle = '#172334'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  let size = Math.max(1, Math.min(96, Math.floor(h*.85))), rows;
  const width = Math.max(1, w-2);
  while (true) {
    ctx.font = '600 ' + size + 'px sans-serif';
    rows = wrap(text, width);
    if (rows.length*size*1.15 <= h || size === 1) break;
    size = Math.max(1, Math.floor(size * .88));
  }
  const dy = size*1.15;
  rows.forEach((line, i) => ctx.fillText(line, w/2, (h + (2*i+1-rows.length)*dy)/2, width));
  ctx.restore();
}

function draw() {
  ctx.putImageData(page.pixels, 0, 0);
  if (enabled && translations) page.items.forEach((item, i) => paint(item, translations[i]));
  id('toggle').setAttribute('aria-pressed', String(enabled));
  details.hidden = !(enabled && translations);
  if (details.hidden) details.open = false;
}

function reset() {
  ++serial;
  engine?.close(); engine = null; enabled = false;
  if (page) draw();
}

function button() {
  if (!inventory || !page) return;
  const pairs = modelPairs(page.source, id('target').value);
  const missing = pairs.filter(k => !inventory[k].ready);
  const mb = Math.ceil(missing.reduce((n,k) => n+inventory[k].bytes, 0)/1e6);
  id('toggle').textContent = enabled ? '显示原图' : mb ? '下载语言包并显示译文（' + mb + ' MB）' : '显示译文';
  id('toggle').disabled = false;
}

async function json(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw Error(data.error || '语言包不可用');
  return data;
}

id('toggle').onclick = async () => {
  if (enabled) { reset(); button(); status('正在显示原图'); return; }
  const turn = ++serial;
  const pairs = modelPairs(page.source, id('target').value);
  enabled = true; draw(); button();
  try {
    if (!translations) {
      for (const pair of pairs) {
        if (inventory[pair].ready) continue;
        status('正在安装语言包…');
        await json('/api/translation-models/' + pair + '/install', {method:'POST'});
        inventory[pair].ready = true;
        if (turn !== serial) return;
      }
      status('正在本机翻译…');
      const local = engine = new LocalTranslator();
      await local.prepare(pairs, inventory);
      if (turn !== serial) return;
      const result = await local.translate(page.items.map(box => box.text));
      if (turn !== serial) return;
      if (result.length !== page.items.length || result.some(s => !s?.trim())) throw Error('本页未取得完整译文');
      translations = result;
      local.close(); engine = null;
      list.replaceChildren(...result.map((s, i) => {
        const li = document.createElement('li'); li.textContent = page.items[i].text + ' · ' + s; return li;
      }));
    }
    draw(); button(); status('本页已显示 ' + translations.length + ' 处译文');
  } catch (e) {
    if (turn === serial) { reset(); button(); status(e.message || '翻译失败，可重试'); }
  }
};
id('target').onchange = () => {
  reset(); translations = null; list.replaceChildren(); button(); status('正在显示原图');
};

async function show(input, image) {
  if (page) { image.close(); return; }
  canvas.width = image.width; canvas.height = image.height;
  ctx.drawImage(image, 0, 0);
  image.close();
  page = {pixels:ctx.getImageData(0, 0, canvas.width, canvas.height), items:input.items, source:input.source};
  id('page').textContent = '原第 ' + input.number + ' 页';
  for (const [lang, label] of Object.entries(names)) {
    if (lang !== page.source) id('target').add(new Option(label, lang));
  }
  draw(); status('正在显示原图');
  inventory = await json('/api/translation-models');
  id('target').disabled = false; button();
}

async function receive() {
  if (window.parent !== window) {
    window.addEventListener('message', event => {
      if (event.source !== parent || event.origin !== location.origin || event.data?.type !== 'dialogue-page') return;
      show(event.data, event.data.image).catch(e => status(e.message));
    });
    parent.postMessage({type:'dialogue-ready'}, location.origin);
  } else {
    // The native view supplies these two resources only for its bound bitmap.
    const [input, image] = await Promise.all([json('./input.json'),
      fetch('./page.png').then(r => r.blob()).then(blob => createImageBitmap(blob))]);
    await show(input, image);
  }
}
receive().catch(e => status(e.message || '本页不可用'));
window.addEventListener('pagehide', () => {
  reset(); page = inventory = translations = null; list.replaceChildren();
});
