import {LocalTranslator} from './local_translation.js';

const id = key => document.getElementById(key);
const panel = document.querySelector('main');
const entry = new URLSearchParams(location.hash.slice(1));
const bookPath = '/api/books/' + encodeURIComponent(entry.get('key'));
const labels = {zh:'中文', en:'英语', fr:'法语'};
const memory = new Map();
const groupSize = 8;
const prefKey = 'paragraph-translation:' + entry.get('key');
let inventory, chapter, lines = [], start = 0, sequence = 0, chapterTurn = 0;
let session, prepared, active = false, installing = false;
const notice = text => { id('notice').textContent = text; };

async function json(url, options) {
  const response = await fetch(url, {cache:'no-store', ...options});
  const data = await response.json();
  if (!response.ok) throw Error(data.error || '本地请求未完成');
  return data;
}

function pairs() {
  const from = id('source').value, to = id('target').value;
  return from === 'zh' && to === 'fr' ? ['zhen', 'enfr'] : [from + to];
}

function targets(preferred) {
  const from = id('source').value;
  id('target').replaceChildren(...Object.entries(labels).filter(([lang]) => lang !== from)
    .map(([lang, label]) => new Option(label, lang)));
  if (preferred && preferred !== from && labels[preferred]) id('target').value = preferred;
}

function stop() {
  ++sequence;
  session?.close();
  session = prepared = null;
}

function buttons() {
  const missing = inventory ? pairs().filter(pair => !inventory[pair].ready) : [];
  const mb = missing.reduce((n, pair) => n + inventory[pair].bytes, 0) / 1e6;
  id('start').textContent = mb ? '下载语言包并翻译（' + Math.ceil(mb) + ' MB）' : '翻译本章';
  id('start').disabled = !inventory || !chapter || !lines.length || installing;
  id('prev').disabled = start === 0;
  id('next').disabled = start + groupSize >= lines.length;
  id('range').textContent = lines.length ? (start + 1) + '–' +
    Math.min(start + groupSize, lines.length) + ' / ' + lines.length + ' 段' : '';
}

async function render() {
  const turn = ++sequence;
  panel.replaceChildren();
  const work = [];
  lines.slice(start, start + groupSize).forEach((raw, i) => {
    const number = start + i;
    const row = document.createElement('section');
    row.dataset.paragraph = number;
    row.setAttribute('aria-label', '第 ' + (number + 1) + ' 段');
    const original = document.createElement('p'), translated = document.createElement('p');
    original.lang = id('source').value;
    translated.lang = id('target').value;
    if (Object.hasOwn(chapter.images || {}, raw) || chapter.unavailable_images?.includes(raw)) {
      original.textContent = chapter.images?.[raw]?.alt || '插图';
      translated.textContent = '插图';
    } else {
      original.textContent = raw;
      work.push({raw, translated});
    }
    row.append(original, translated);
    panel.append(row);
  });
  panel.scrollTop = 0;
  buttons();
  if (!active || !work.length) return;
  try {
    notice('正在本机翻译…');
    if (!session) {
      session = new LocalTranslator();
      prepared = session.prepare(pairs(), inventory);
    }
    await prepared;
    if (turn !== sequence) return;
    const answers = await session.translate(work.map(item => item.raw));
    if (turn !== sequence) return;
    if (answers.length !== work.length || answers.some(text => !text?.trim())) throw Error('未取得完整译文');
    answers.forEach((text, i) => { work[i].translated.textContent = text; });
    notice('本组译文已就绪');
  } catch (e) {
    if (turn === sequence) { active = false; stop(); notice(e.message || '翻译失败，可重试'); }
  }
}

function rememberPosition() {
  if (!chapter) return;
  const top = panel.getBoundingClientRect().top;
  const row = Array.from(panel.children).find(el => el.getBoundingClientRect().bottom > top + 1);
  memory.set(chapter.url, {revision:chapter.revision, paragraph:row ? Number(row.dataset.paragraph) : start});
}

async function openChapter(option, position) {
  rememberPosition();
  const turn = ++chapterTurn;
  ++sequence;
  chapter = null; lines = []; start = 0; panel.replaceChildren(); buttons();
  notice('正在读取本地章节…');
  try {
    if (!option) throw Error('原章节已移除或无法唯一定位，请返回原文重新选择');
    const url = option.value;
    const ch = await json(bookPath + '/chapter/' + option.dataset.index + '?' + new URLSearchParams({chapter_url:url}));
    if (turn !== chapterTurn) return;
    if (!ch.downloaded || ch.url !== url || !ch.revision) throw Error('本地正文已变化，请返回后重新打开');
    const saved = position || memory.get(url);
    if (saved && saved.revision !== ch.revision) throw Error('章节已修订，请从原文重新定位');
    chapter = ch; lines = readableLines(ch);
    start = Math.max(0, Math.min(Number(saved?.paragraph) || 0, lines.length - 1));
    if (position) {
      let from = /\p{Script=Han}/u.test(lines.slice(0, 5).join('')) ? 'zh' : 'en', to;
      try {
        const pref = entry.get('private') !== '1' && JSON.parse(localStorage.getItem(prefKey));
        if (pref && ['en','zh'].includes(pref.from)) { from = pref.from; to = pref.to; }
      } catch {}
      id('source').value = from; targets(to);
    }
    notice(lines.length ? '首次下载仅获取语言包；翻译在本机完成。' : '本章没有可对照的正文');
    await render();
  } catch (e) { if (turn === chapterTurn) notice(e.message); }
}

async function launch() {
  const turn = sequence;
  installing = true; buttons();
  try {
    for (const pair of pairs()) {
      if (inventory[pair].ready) continue;
      notice('正在安装语言包…');
      await json('/api/translation-models/' + pair + '/install', {method:'POST'});
      inventory[pair].ready = true;
    }
    if (turn !== sequence) return;
    try {
      if (entry.get('private') !== '1') localStorage.setItem(prefKey,
        JSON.stringify({from:id('source').value, to:id('target').value}));
    } catch {}
    active = true;
    await render();
  } catch (e) { if (turn === sequence) notice(e.message); }
  finally { installing = false; buttons(); }
}

function changeLanguages() {
  stop(); active = false;
  notice('选择翻译后会在本机生成译文。');
  render();
}
id('source').onchange = () => { targets(id('target').value); changeLanguages(); };
id('target').onchange = changeLanguages;
id('chapter').onchange = () => openChapter(id('chapter').selectedOptions[0]);
id('prev').onclick = () => { start = Math.max(0, start - groupSize); render(); };
id('next').onclick = () => { start += groupSize; render(); };
id('start').onclick = launch;
window.addEventListener('pagehide', stop);

async function init() {
  const [book, models] = await Promise.all([json(bookPath), json('/api/translation-models')]);
  inventory = models;
  const counts = new Map();
  for (const row of book.chapters) counts.set(row.url, 1 + (counts.get(row.url) || 0));
  for (const row of book.chapters) {
    if (!row.downloaded || !row.url || counts.get(row.url) !== 1) continue;
    const option = new Option(row.name, row.url);
    option.dataset.index = row.index;
    id('chapter').append(option);
  }
  targets();
  id('chapter').value = entry.get('url');
  await openChapter(id('chapter').selectedOptions[0], {
    revision:entry.get('revision'), paragraph:entry.get('paragraph')
  });
}
init().catch(e => notice(e.message || '无法打开本机书库'));
