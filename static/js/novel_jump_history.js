// One instance per open reader. The cursor only moves after the reader has
// verified and displayed the destination. Ordinary reading never appends a stop.
function makeNovelJumpHistory() {
  const maxPoints = 50;
  const entries = [];
  let cursor = -1;
  let arrivalEdge = null;

  function samePoint(a, b) {
    return a && b && a.url === b.url && a.revision === b.revision &&
      a.paragraph === b.paragraph && (a.offset ?? 0) === (b.offset ?? 0) &&
      (a.fraction ?? 0) === (b.fraction ?? 0);
  }

  function departure(edge) {
    // A search hit may be centered, or several paragraphs may share a screen.
    // Keep the hit itself while the viewport is still where the jump left it.
    if (samePoint(edge, arrivalEdge) && Math.abs(edge.inset - arrivalEdge.inset) < 1) {
      return entries[cursor];
    }
    return edge;
  }

  function commit(origin, destination, edge, selection) {
    if (!destination) return;
    if (selection !== undefined) {
      if (!entries[selection]) return;
      if (origin) entries[cursor] = origin;
      cursor = selection;
      entries[cursor] = destination;
    } else {
      if (!origin || samePoint(origin, destination)) return;
      if (cursor < 0) cursor = 0;
      entries.splice(cursor, entries.length - cursor, origin, destination);
      if (entries.length > maxPoints) entries.splice(0, entries.length - maxPoints);
      cursor = entries.length - 1;
    }
    arrivalEdge = edge;
  }

  function clear() {
    entries.length = 0;
    cursor = -1;
    arrivalEdge = null;
  }

  return {entries, get cursor() { return cursor; }, departure, commit, clear};
}

function bindNovelJumpHistory({read, capture, closeToc}) {
  const history = makeNovelJumpHistory();
  const dialog = document.querySelector('#jump-history');
  const list = dialog.querySelector('ol');
  const status = dialog.querySelector('[role=status]');
  const previous = dialog.querySelector('[data-step="-1"]');
  const next = dialog.querySelector('[data-step="1"]');
  const shortcut = document.querySelector('#publication-back');
  const shortcutStatus = document.querySelector('#publication-back-status');
  let request = 0;

  function update() {
    shortcut.hidden = history.cursor <= 0;
    shortcutStatus.textContent = '';
    if (!dialog.open) return;
    previous.disabled = history.cursor <= 0;
    next.disabled = history.cursor + 1 >= history.entries.length;
    status.textContent = history.entries.length ? '' : '本次阅读还没有跳转';
    const fragment = document.createDocumentFragment();
    history.entries.forEach((point, i) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = point.title + ' · ' +
        (point.paragraph === -1 ? '章标题' : '第 ' + (point.paragraph + 1) + ' 段');
      if (point.character > 1) button.append(' · 第 ' + point.character + ' 字符');
      if (i === history.cursor) {
        button.setAttribute('aria-current', 'location');
        button.append('（当前位置）');
      }
      button.onclick = () => move(i);
      const row = document.createElement('li');
      row.append(button);
      fragment.append(row);
    });
    list.replaceChildren(fragment);
  }

  async function move(i, inline = false) {
    const target = history.entries[i];
    if (!target) return;
    const ticket = ++request;
    const current = () => ticket === request && (inline
      ? !document.querySelector('dialog[open], #m-sheet.open, .reader-side.open')
      : dialog.open);
    const message = inline ? shortcutStatus : status;
    message.textContent = '正在核对章节…';
    try {
      await read(target, current, () => {
        if (!inline) dialog.close();
        closeToc();
      }, {selection:i});
    } catch (error) {
      if (current()) message.textContent = error.message;
    } finally {
      if (ticket === request && message.textContent === '正在核对章节…') message.textContent = '';
    }
  }

  document.querySelector('#jump-history-open').onclick = () => {
    ++request;
    dialog.showModal();
    update();
  };
  previous.onclick = () => move(history.cursor - 1);
  next.onclick = () => move(history.cursor + 1);
  shortcut.onclick = () => move(history.cursor - 1, true);
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  function clear() {
    ++request;
    if (dialog.open) dialog.close();
    history.clear();
    list.replaceChildren();
    update();
  }
  return {
    clear,
    departure: () => history.departure(capture()),
    commit(origin, target, selection) {
      const edge = capture();
      history.commit(origin, target || edge, edge, selection);
      update();
    }
  };
}

if (typeof module !== 'undefined' && module.exports) module.exports = {makeNovelJumpHistory};
