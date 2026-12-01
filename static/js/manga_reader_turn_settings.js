// Physical arrow keys follow the book direction. Page keys always follow page order.
const mangaTurnActions = [
  {id:'left', label:'向左翻', key:'ArrowLeft'}, {id:'right', label:'向右翻', key:'ArrowRight'},
  {id:'previous', label:'上一页', key:'PageUp'}, {id:'next', label:'下一页', key:'PageDown'},
  {id:'previousChapter', label:'上一话', key:'Home'}, {id:'nextChapter', label:'下一话', key:'End'}
];
const mangaTurnKeys = [
  ...mangaTurnActions.map(action => action.key), ...'abcdefghijklmnopqrstuvwxyz0123456789'
];
const mangaBandWidths = [10, 20, 25, 33, 38];
const mangaEdgeActions = ['direction', 'previous', 'next', 'off'];

function mangaTurnPreferences(saved) {
  const prefs = {width:33, left:'direction', right:'direction', keys:{}};
  if (mangaBandWidths.includes(saved?.width)) prefs.width = saved.width;
  for (const side of ['left', 'right']) {
    if (mangaEdgeActions.includes(saved?.[side])) prefs[side] = saved[side];
  }
  const assigned = new Set();
  for (const {id, key} of mangaTurnActions) {
    const value = saved?.keys?.[id] ?? key;
    if (value !== '' && (!mangaTurnKeys.includes(value) || assigned.has(value))) {
      prefs.keys = Object.fromEntries(mangaTurnActions.map(action => [action.id, action.key]));
      break;
    }
    prefs.keys[id] = value;
    if (value) assigned.add(value);
  }
  return prefs;
}

function mangaEdgeStep(prefs, side, rtl) {
  switch (prefs[side]) {
    case 'off': return 0;
    case 'previous': return -1;
    case 'next': return 1;
    default: return (side === 'left' ? -1 : 1) * (rtl ? -1 : 1);
  }
}

function bindMangaTurnSettings(settings, save, refreshZones) {
  const panel = document.getElementById('turn-settings');
  const width = document.getElementById('turn-width');
  const left = document.getElementById('turn-left');
  const right = document.getElementById('turn-right');
  const status = document.getElementById('turn-feedback');
  const bindings = new Map();
  settings.turn = mangaTurnPreferences(settings.turn);
  const labelKey = key => key.length === 1 ? key.toUpperCase() : key;
  for (const percent of mangaBandWidths) width.add(new Option(percent + '%', String(percent)));
  for (const choice of [left, right]) {
    for (const [i, label] of ['跟随本书页序', '上一页', '下一页', '禁用'].entries()) {
      choice.add(new Option(label, mangaEdgeActions[i]));
    }
  }
  for (const {id, label} of mangaTurnActions) {
    const row = document.createElement('div');
    row.className = 'st-row';
    const caption = document.createElement('label');
    caption.textContent = label;
    const select = document.createElement('select');
    select.id = 'turn-key-' + id;
    caption.htmlFor = select.id;
    row.append(caption);
    select.add(new Option('未绑定', ''));
    for (const key of mangaTurnKeys) select.add(new Option(labelKey(key), key));
    row.append(select);
    panel.querySelector('.turn-keys').append(row);
    bindings.set(id, select);
    select.addEventListener('change', () => {
      const value = select.value;
      const owner = value && mangaTurnActions.find(action => action.id !== id && settings.turn.keys[action.id] === value);
      if (owner) {
        status.textContent = labelKey(value) + ' 已用于「' + owner.label + '」，请先解绑或换键。';
        select.value = settings.turn.keys[id];
        return;
      }
      settings.turn.keys[id] = value;
      save();
      status.textContent = label + (value ? '已绑定 ' + labelKey(value) : '已解绑');
    });
  }
  function sync() {
    document.documentElement.style.setProperty('--manga-turn-band', String(settings.turn.width / 100));
    width.value = String(settings.turn.width);
    left.value = settings.turn.left;
    right.value = settings.turn.right;
    for (const [id, select] of bindings) select.value = settings.turn.keys[id];
    panel.querySelector('fieldset').disabled = settings.flip === 'swipe';
  }
  for (const [select, name] of [[width, 'width'], [left, 'left'], [right, 'right']]) {
    select.addEventListener('change', () => {
      settings.turn[name] = name === 'width' ? Number(select.value) : select.value;
      save();
      sync();
      refreshZones();
      status.textContent = '';
    });
  }
  document.getElementById('turn-reset').addEventListener('click', () => {
    settings.turn = mangaTurnPreferences();
    setFlipMode('zone');
    status.textContent = '已恢复默认边缘、点击翻页和快捷键。';
  });
  sync();
  return sync;
}
