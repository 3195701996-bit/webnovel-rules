// Load the local converter only when a display variant is requested. A failed
// script or dictionary can be retried without reloading the reader.
function bindNovelHanMode(apply) {
  const select = document.querySelector('#novel-han-mode');
  const retry = document.querySelector('#novel-han-retry');
  const status = document.querySelector('#novel-han-status');
  const key = 'reader_han_mode';
  const original = text => text;
  let scriptLoad, ticket = 0, active = 'original';

  function loadScript() {
    if (window.NovelHanDisplay) return Promise.resolve();
    if (!scriptLoad) {
      const script = document.createElement('script');
      script.src = '/static/js/novel_han_display.js';
      scriptLoad = new Promise((resolve, reject) => {
        script.onload = () => window.NovelHanDisplay ? resolve() : reject(Error('转换器未就绪'));
        script.onerror = () => reject(Error('转换器读取失败'));
        document.head.append(script);
      }).catch(error => {
        script.remove();
        scriptLoad = null;
        throw error;
      });
    }
    return scriptLoad;
  }

  async function choose() {
    const mode = select.value;
    const request = ++ticket;
    retry.hidden = true;
    status.textContent = '';
    let next = original, nextMode = mode;
    if (mode !== 'original') {
      status.textContent = '正在加载' + select.selectedOptions[0].text + '字表…';
      try {
        await loadScript();
        if (request !== ticket) return;
        next = await window.NovelHanDisplay.load(mode);
      } catch {
        if (request !== ticket) return;
        nextMode = 'original';
        status.textContent = '字表加载失败，当前显示原文。';
        retry.hidden = false;
      }
    }
    if (request !== ticket) return;
    if (retry.hidden) status.textContent = '';
    if (active !== nextMode) apply(next);
    active = nextMode;
  }
  try {
    const saved = localStorage.getItem(key);
    if (saved === 't2s' || saved === 's2t') select.value = saved;
  } catch {}
  select.onchange = () => {
    try { localStorage.setItem(key, select.value); } catch {}
    choose();
  };
  retry.onclick = choose;
  choose();
  return () => active;
}
