const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');

const reader = fs.readFileSync('templates/manga_reader.html', 'utf8');
const scriptName = 'manga_reader_image_settings.js';
const script = fs.readFileSync('static/js/' + scriptName, 'utf8');
const init = reader.match(/const SETTINGS_KEY = [\s\S]+?bindMangaImageSettings\(settings, saveSettings, paletteBookKey\);/)[0];
const storageKey = 'manga_reader_settings';

function openReader(storage) {
  const controls = new Map();
  const properties = new Map();
  const flags = new Map();
  for (const [attrs, id] of reader.matchAll(/<[^<>]*\sid="(image-[\w-]+)"[^<>]*>/g)) {
    const element = new EventTarget();
    element.id = id;
    const attr = name => attrs.match(new RegExp(' ' + name + '="([^"]*)"'))?.[1];
    element.defaultValue = attr('value');
    element.setAttribute = (name, value) => { element[name] = value; };
    if (attr('type') === 'range') {
      let percent = Number(element.defaultValue);
      Object.defineProperties(element, {
        value: {
          get: () => String(percent),
          set: value => { percent = Math.max(Number(attr('min')), Math.min(Number(attr('max')), Number(value))); },
        },
        valueAsNumber: {get: () => percent},
      });
    }
    controls.set(id, element);
  }
  const document = {
    getElementById: id => controls.get(id),
    body: {style:{setProperty:(name, value) => properties.set(name, value)},
      toggleAttribute:(name, enabled) => flags.set(name, enabled)},
  };
  vm.runInNewContext(script + '\n' + init, {document, localStorage:storage, SOURCE:'local_cbz', CID:'atlas', IDENTITY_SOURCE:s => s});
  return {get:id => controls.get('image-' + id), filter:() => properties.get('--manga-image-filter'),
    adjusted:() => flags.get('data-image-adjusted')};
}

test('both reader image layouts and the magnifier canvas share the image-only filter', () => {
  assert.ok(reader.includes('<script src="/static/js/' + scriptName + '"></script>'));
  const css = reader.match(/<style>([\s\S]*?)<\/style>/)[1];
  const selectors = [...css.matchAll(/([^{}]+)\{[^{}]*filter:\s*var\(--manga-image-filter\b[^{}]*\}/g)]
    .flatMap(match => match[1].split(',').map(s => s.trim()));
  assert.deepEqual(selectors.sort(), ['#reader-lens canvas', '#stage .img-wrap img', '#stage img.page-img']);
  for (const id of ['contrast', 'saturation', 'invert']) assert.ok(reader.includes('for="image-' + id + '"'));
});

test('adjustments persist across reader loads, including zero saturation and reset under night mode', () => {
  const legacy = {mode:'double', flip:'swipe', bright:'night', brightVal:32, background:'adaptive', prefetchPages:5};
  const store = new Map([[storageKey, JSON.stringify(legacy)]]);
  const storage = {getItem:key => store.get(key), setItem:(key, value) => store.set(key, value)};
  let page = openReader(storage);
  assert.equal(page.filter(), 'none');
  assert.deepEqual(JSON.parse(store.get(storageKey)), legacy);
  page.get('contrast').value = 135;
  page.get('contrast').dispatchEvent(new Event('input'));
  assert.equal(page.get('contrast-value').textContent, '135%');
  assert.equal(page.get('contrast')['aria-valuetext'], '135%');
  page.get('saturation').value = 0;
  page.get('saturation').dispatchEvent(new Event('input'));
  page.get('invert').checked = true;
  page.get('invert').dispatchEvent(new Event('change'));
  assert.equal(page.filter(), 'saturate(0%) contrast(135%) invert(1)');
  assert.equal(page.adjusted(), true);
  assert.deepEqual(JSON.parse(store.get(storageKey)), {...legacy, imageContrast:135, imageSaturation:0, imageInvert:true});

  page = openReader(storage);
  assert.equal(page.filter(), 'saturate(0%) contrast(135%) invert(1)');
  assert.equal(page.get('saturation')['aria-valuetext'], '0%');
  page.get('reset').dispatchEvent(new Event('click'));
  assert.equal(page.filter(), 'none');
  assert.deepEqual(JSON.parse(store.get(storageKey)), {...legacy, imageContrast:100, imageSaturation:100, imageInvert:false});
  page = openReader(storage);
  assert.equal(page.adjusted(), false);
  assert.equal(page.get('contrast-value').textContent, '100%');
  assert.equal(page.get('saturation-value').textContent, '100%');
  assert.equal(page.get('invert').checked, false);
});

test('invalid preferences and unavailable storage still allow in-session adjustments', () => {
  const storage = {getItem:() => '{"imageContrast":null,"imageSaturation":999,"imageInvert":"false"}',
    setItem() { throw new Error('Storage unavailable'); }};
  const page = openReader(storage);
  assert.equal(page.filter(), 'saturate(200%) contrast(100%) invert(0)');
  page.get('reset').dispatchEvent(new Event('click'));
  assert.equal(page.filter(), 'none');
});

// Evaluate the emitted CSS operations with channel clipping between functions.
function redPixel(filter) {
  let rgb = [1, 0, 0];
  for (const operation of filter.split(' ')) {
    const [, name, value] = operation.match(/^(contrast|saturate|invert)\((\d+)%?\)$/);
    const factor = Number(value) / 100;
    const gray = .213 * rgb[0] + .715 * rgb[1] + .072 * rgb[2];
    rgb = rgb.map(channel => {
      if (name === 'invert') return Number(value) === 1 ? 1 - channel : channel;
      const center = name === 'contrast' ? .5 : gray;
      return Math.max(0, Math.min(1, center + factor * (channel - center)));
    });
  }
  return rgb.map(channel => Math.round(255 * channel));
}

test('the filter switches order at 100% and inverts after both color adjustments', () => {
  const page = openReader({getItem:() => null, setItem() {}});
  for (const [contrast, saturation, invert, filter, pixel] of [
    [200, 0, false, 'saturate(0%) contrast(200%) invert(0)', [0, 0, 0]],
    [200, 0, true, 'saturate(0%) contrast(200%) invert(1)', [255, 255, 255]],
    [100, 0, false, 'saturate(0%) contrast(100%) invert(0)', [54, 54, 54]],
    [99, 0, false, 'contrast(99%) saturate(0%) invert(0)', [55, 55, 55]],
    [50, 200, true, 'contrast(50%) saturate(200%) invert(1)', [0, 218, 218]],
  ]) {
    page.get('contrast').value = contrast;
    page.get('saturation').value = saturation;
    page.get('invert').checked = invert;
    page.get('contrast').dispatchEvent(new Event('input'));
    assert.equal(page.filter(), filter);
    assert.deepEqual(redPixel(page.filter()), pixel);
  }
});

test('each named reset button restores and persists just its slider', () => {
  const saved = {imageContrast:135, imageSaturation:0, imageInvert:true, bright:'custom', brightVal:27};
  for (const [id, label, key] of [
    ['contrast', '对比度', 'imageContrast'], ['saturation', '饱和度', 'imageSaturation'],
  ]) {
    let record = JSON.stringify(saved);
    const storage = {getItem:() => record, setItem:(_, value) => { record = value; }};
    const page = openReader(storage);
    assert.match(reader, new RegExp('<button[^>]+id="image-' + id + '-reset"[^>]+aria-label="恢复' + label + '至 100%"'));
    page.get(id + '-reset').dispatchEvent(new Event('click'));
    assert.equal(page.get(id)['aria-valuetext'], '100%');
    const restored = JSON.parse(record);
    for (const [name, value] of Object.entries(saved)) assert.equal(restored[name], name === key ? 100 : value);
    assert.equal(openReader(storage).filter(), page.filter());
  }
});
