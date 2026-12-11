// Preview is confined to the control. Only the release operates on the reading layout.
function bindNovelChapterSeek(layout, generation, savePosition) {
  const paper = document.querySelector('#paper');
  const bar = document.querySelector('#chapter-dock');
  const range = document.querySelector('#chapter-seek');
  const label = document.querySelector('#chapter-seek-place');
  const counter = document.querySelector('#reader-pages output');
  const previous = document.querySelector('#reader-pages [data-turn="-1"]');
  const next = document.querySelector('#reader-pages [data-turn="1"]');
  let edit = null, discard = false, frame = 0;

  function valid(state) {
    return edit && state && state.flow === edit.flow && state.paged === edit.paged &&
      state.max === edit.max && generation() === edit.generation;
  }
  function paint() {
    frame = 0;
    const state = layout.seekState();
    bar.hidden = !state;
    if (!state) { edit = null; return; }
    if (edit && !valid(state)) cancel();
    range.min = state.min;
    range.max = state.max;
    range.disabled = state.max === state.min;
    if (!edit) range.value = state.value;
    const value = Number(range.value);
    const position = state.paged ? value + ' / ' + state.max + ' 屏' : value + '%';
    const paragraph = layout.paragraphAtSeek(value);
    const text = (edit ? '预览 · ' : '') + (paragraph < 0 ? '章首' : '第 ' + (paragraph + 1) + ' 段');
    if (counter.value !== position) counter.value = position;
    if (label.textContent !== text) label.textContent = text;
    range.setAttribute('aria-valuetext', position + '，' + text);
    previous.disabled = state.atStart;
    next.disabled = state.atEnd;
  }
  function schedule() {
    if (!frame) frame = requestAnimationFrame(paint);
  }
  function begin(kind) {
    const state = layout.seekState();
    if (!state || range.disabled) return;
    discard = false;
    edit = {...state, kind, generation:generation()};
  }
  function cancel() {
    if (!edit) return;
    edit = null;
    discard = true;
    schedule();
  }
  function finish() {
    const value = Number(range.value);
    const apply = valid(layout.seekState());
    edit = null;
    discard = true;
    if (apply && layout.seek(value)) savePosition();
    paint();
  }
  range.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0) { cancel(); return; }
    begin('pointer');
    if (edit) edit.pointerId = event.pointerId;
  });
  function release(kind) {
    if (edit?.kind === kind) finish();
    // Discard the native change that can follow pointerup/keyup, then accept
    // the next accessibility action even when it has no keyboard/pointer events.
    setTimeout(() => { if (!edit) discard = false; }, 0);
  }
  window.addEventListener('pointerup', event => {
    if (edit?.kind !== 'pointer' || edit.pointerId === event.pointerId) release('pointer');
  });
  range.addEventListener('pointercancel', cancel);
  range.addEventListener('lostpointercapture', cancel);
  range.addEventListener('input', () => {
    if (!edit && !discard) begin('assistive');
    paint();
  });
  range.addEventListener('change', () => {
    if (!edit && !discard) begin('assistive');
    if (edit?.kind === 'assistive') release('assistive');
  });
  const steps = ['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','PageUp','PageDown','Home','End'];
  range.addEventListener('keydown', event => {
    if (event.key === 'Escape' && edit) {
      event.preventDefault();
      cancel();
      paint();
    } else if (steps.includes(event.key) && !event.repeat) begin('keyboard');
  });
  range.addEventListener('keyup', event => {
    if (steps.includes(event.key)) release('keyboard');
  });
  range.addEventListener('focus', () => { discard = false; });
  range.addEventListener('blur', cancel);
  window.addEventListener('blur', cancel);
  window.addEventListener('pagehide', cancel);
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancel(); });
  window.addEventListener('resize', () => { cancel(); schedule(); });
  window.addEventListener('scroll', schedule, {passive:true});
  paper.addEventListener('scroll', schedule, {capture:true,passive:true});
  paper.addEventListener('load', schedule, true);
  new MutationObserver(schedule).observe(document.body, {attributes:true, attributeFilter:['data-novel-tools-hidden']});
  new ResizeObserver(schedule).observe(paper);
  new ResizeObserver(() => {
    if (bar.offsetHeight) document.body.style.setProperty('--chapter-dock-height', bar.offsetHeight + 'px');
  }).observe(bar);
  new MutationObserver(schedule).observe(paper, {childList:true, attributes:true, attributeFilter:['class','data-guide']});
  paint();
  return {previewing:() => edit !== null, refresh:paint};
}
