// Read fresh standard-mapped samples. Each pad must pass through neutral after
// connection, focus changes, or an action (including an action owned by a panel).
function bindReaderGamepad({canvas, panel, closePanel, catalog, turn, chapter, back}) {
  const toggle = document.getElementById('reader-gamepad');
  const key = 'reader_gamepad_enabled';
  try { toggle.checked = localStorage.getItem(key) !== 'false'; } catch {}
  function unavailable() {
    toggle.checked = false;
    toggle.disabled = true;
    document.getElementById('gamepad-help').textContent = '此浏览器环境无法读取手柄。';
  }
  if (typeof navigator.getGamepads !== 'function') { unavailable(); return; }

  // The list keeps DOM focus across segment changes. Only the marked, still
  // mounted row can be confirmed; titles and filtered offsets are not identities.
  const list = catalog.list;
  let selected = null;
  function selectRow(row) {
    selected?.removeAttribute('data-gamepad-selected');
    selected = row;
    if (!row) { list.removeAttribute('aria-activedescendant'); return; }
    row.setAttribute('data-gamepad-selected', '');
    list.setAttribute('aria-activedescendant', row.id);
    // Scroll only the catalog; opening or cancelling must preserve the reading position.
    const bounds = list.getBoundingClientRect(), item = row.getBoundingClientRect();
    if (item.top < bounds.top || item.bottom > bounds.bottom) {
      list.scrollTop += item.top - bounds.top - (list.clientHeight - item.height) / 2;
    }
  }
  const rendered = new MutationObserver(() => {
    if (!list.contains(selected)) selectRow(catalog.first());
  });
  list.addEventListener('blur', () => {
    rendered.disconnect();
    selectRow(null);
  });
  function browse(action, overlay) {
    if (!['confirm', 'up', 'down'].includes(action)) return;
    if (!selected || !list.contains(selected)) {
      selectRow(catalog.first());
    } else if (action === 'confirm') {
      if (catalog.busy?.()) return;
      const row = selected;
      if (overlay) closePanel();
      canvas.focus({preventScroll:true});
      row.click();
    } else {
      const next = catalog.adjacent(selected, action === 'down' ? 1 : -1);
      if (next) selectRow(next);
    }
  }

  function handle(action) {
    const dialog = document.activeElement?.closest('dialog[open]') || document.querySelector('dialog[open]');
    const overlay = panel();
    const focus = document.activeElement;
    const control = focus?.isContentEditable || focus?.closest(
      'input, textarea, select, button, a, [role="slider"], [role="textbox"], [role="button"]');
    if (action === 'back') {
      if (dialog) {
        if (dialog.requestClose) dialog.requestClose();
        else dialog.close();
      } else if (overlay) {
        closePanel();
        canvas.focus({preventScroll:true});
      } else if (control || focus === list) {
        canvas.focus({preventScroll:true});
      } else back();
      return;
    }
    if (dialog) return;
    if (focus === list && (!overlay || overlay.contains(list))) { browse(action, overlay); return; }
    if (overlay || control) return;
    if (action === 'confirm') {
      if (focus !== document.body && !canvas.contains(focus)) return;
      catalog.open();
      list.focus({preventScroll:true});
      if (document.activeElement !== list) return;
      rendered.observe(list, {childList:true});
      selectRow(catalog.first());
    } else if (action === 'previousChapter' || action === 'nextChapter') chapter(action === 'nextChapter' ? 1 : -1);
    else turn(action === 'down' || action === 'right' ? 1 : -1, action === 'left' || action === 'right');
  }

  function gesture(pad) {
    const pressed = index => pad.buttons[index]?.pressed;
    if (pressed(1) || pressed(8)) return 'back';
    if (pressed(0)) return 'confirm';
    if (pressed(4)) return 'previousChapter';
    if (pressed(5)) return 'nextChapter';
    if (pressed(14)) return 'left';
    if (pressed(15)) return 'right';
    if (pressed(12)) return 'up';
    if (pressed(13)) return 'down';
    const [x = 0, y = 0] = pad.axes;
    const magnitude = Math.max(Math.abs(x), Math.abs(y));
    if (magnitude < 0.35) return 'neutral';
    if (magnitude < 0.65) return 'drift';
    if (Math.abs(x) >= Math.abs(y)) return x < 0 ? 'left' : 'right';
    return y < 0 ? 'up' : 'down';
  }

  let armed = new Map();
  let frame, idle;
  function suspend() {
    cancelAnimationFrame(frame);
    clearTimeout(idle);
    armed.clear();
  }
  function poll() {
    if (!toggle.checked || toggle.disabled || document.hidden || !document.hasFocus()) return;
    let pads;
    try { pads = navigator.getGamepads(); } catch { unavailable(); return; }
    const next = new Map();
    let action;
    for (const pad of pads) {
      if (!pad?.connected || pad.mapping !== 'standard') continue;
      const input = gesture(pad);
      const ready = armed.get(pad.index);
      if (ready && input !== 'neutral' && input !== 'drift') action ??= input;
      next.set(pad.index, input === 'neutral' || (ready && input === 'drift'));
    }
    armed = next;
    if (action) handle(action);
    if (armed.size) frame = requestAnimationFrame(poll);
    else idle = setTimeout(poll, 500);
  }
  function wake() {
    cancelAnimationFrame(frame);
    clearTimeout(idle);
    poll();
  }
  toggle.addEventListener('change', () => {
    try { localStorage.setItem(key, String(toggle.checked)); } catch {}
    suspend();
    wake();
  });
  window.addEventListener('gamepadconnected', wake);
  window.addEventListener('gamepaddisconnected', e => armed.delete(e.gamepad.index));
  for (const event of ['focus', 'pageshow']) window.addEventListener(event, wake);
  for (const event of ['blur', 'pagehide']) window.addEventListener(event, suspend);
  document.addEventListener('visibilitychange', () => document.hidden ? suspend() : wake());
  wake();
}

function leaveGamepadReader(fallback) {
  if (window.navigation?.canGoBack ?? (document.referrer && history.length > 1)) history.back();
  else location.replace(fallback);
}
