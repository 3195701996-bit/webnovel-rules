(() => {
  const {key, pages, private: privateFlag} = document.body.dataset;
  const count = Number(pages), memory = 'pdf-cursor:' + key;
  const view = document.querySelector('main'), img = view.querySelector('img');
  const label = document.querySelector('output');
  const prev = document.querySelector('#prev'), next = document.querySelector('#next');
  const mode = document.querySelector('#mode');
  const single = document.querySelector('#single');
  const progress = document.querySelector('#page-progress');
  const names = ['左上', '左下', '右上', '右下'];
  let page = 1, slot = 0, columns = false, overview = false, loaded = 0;
  try {
    const saved = privateFlag === '0' && JSON.parse(localStorage.getItem(memory));
    if (saved && Number.isInteger(saved.page) && saved.page >= 1 && saved.page <= count &&
        Number.isInteger(saved.slot) && saved.slot >= 0 && saved.slot < 4) {
      page = saved.page; slot = saved.slot; columns = saved.columns === true;
    }
  } catch {}
  const toolsToggle = document.querySelector('#pdf-tools-toggle');
  const header = document.querySelector('#pdf-header'), footer = document.querySelector('#pdf-footer');
  let hideTimer, adjusting = false;
  function scheduleHide() {
    clearTimeout(hideTimer);
    if (header.hidden || loaded !== page || adjusting) return;
    hideTimer = setTimeout(() => {
      const focused = document.activeElement;
      if (((header.contains(focused) || footer.contains(focused)) && focused.matches(':focus-visible')) ||
          document.querySelector('#pdf-search').open) return scheduleHide();
      tools(false);
    }, 4000);
  }
  function tools(visible) {
    header.hidden = footer.hidden = !visible;
    toolsToggle.setAttribute('aria-expanded', String(visible));
    toolsToggle.setAttribute('aria-label', visible ? '隐藏阅读工具' : '显示阅读工具');
    fit(); scheduleHide();
  }
  toolsToggle.onclick = () => tools(header.hidden);
  for (const element of [header, footer]) element.addEventListener('focusout', scheduleHide);
  view.addEventListener('click', event => {
    if (event.target === toolsToggle) return;
    const bounds = view.getBoundingClientRect(), x = event.clientX - bounds.left;
    if (x < bounds.width / 3) step(-1);
    else if (x > bounds.width * 2 / 3) step(1);
  });
  function fit() {
    if (loaded !== page) return;
    const divided = columns && !overview;
    fitPageViewport(img, view, divided
      ? {x:Math.floor(slot / 2) / 2, y:slot % 2 / 2, w:.5, h:.5}
      : {x:0, y:0, w:1, h:1});
  }
  function draw() {
    const ready = loaded === page;
    img.hidden = !ready;
    const part = columns && !overview;
    label.textContent = '第 ' + page + ' / ' + count + ' 页 · ' + (part ? names[slot] : '整页');
    mode.textContent = overview ? '返回原栏' : columns ? '查看整页' : '双栏阅读';
    single.hidden = !overview;
    mode.disabled = !ready;
    progress.value = page;
    progress.disabled = !ready || count <= 1;
    prev.disabled = !ready || overview || (page === 1 && (!part || slot === 0));
    next.disabled = !ready || overview || (page === count && (!part || slot === 3));
    fit(); scheduleHide();
  }
  function showPage() {
    loaded = 0;
    draw();
    img.onload = () => { loaded = page; draw(); save(); };
    img.onerror = () => {
      tools(true);
      label.textContent = '第 ' + page + ' 页无法显示';
      mode.disabled = false; mode.textContent = '重新读取';
      prev.disabled = page <= 1; next.disabled = page >= count;
    };
    img.src = '/api/pdf/' + key + '/page/' + page + '.png';
  }
  function save() {
    if (privateFlag === '0') {
      try { localStorage.setItem(memory, JSON.stringify({page, slot, columns})); } catch {}
    }
  }
  function step(delta) {
    if ((delta < 0 ? prev : next).disabled) return;
    const old = page;
    if (columns && loaded === page) {
      const n = (page - 1) * 4 + slot + delta;
      page = 1 + Math.floor(n / 4); slot = n % 4;
    } else { page += delta; slot = 0; }
    if (old !== page) showPage();
    else { draw(); save(); }
  }
  mode.onclick = () => {
    if (!loaded) return showPage();
    if (columns) overview = !overview;
    else { columns = true; save(); }
    draw();
  };
  single.onclick = () => { overview = false; columns = false; draw(); save(); };
  prev.onclick = () => step(-1); next.onclick = () => step(1);
  progress.oninput = () => {
    adjusting = true; scheduleHide();
    label.textContent = '跳到第 ' + progress.value + ' / ' + count + ' 页';
  };
  progress.onchange = () => {
    adjusting = false;
    const target = Number(progress.value);
    if (progress.disabled || !Number.isInteger(target) || target < 1 || target > count) return;
    const changed = target !== page;
    page = target; slot = 0; overview = false;
    if (changed) showPage();
    else { draw(); save(); }
  };
  progress.onpointerdown = () => { adjusting = true; scheduleHide(); };
  progress.onpointerup = () => { adjusting = false; scheduleHide(); };
  progress.onpointercancel = () => { adjusting = false; draw(); };
  window.addEventListener('keydown', e => {
    if (document.querySelector('#pdf-search').open) return;
    if (e.key === 'Escape') { tools(false); return; }
    if (e.target.closest('input,textarea,select,[contenteditable]')) return;
    if (e.key.toLowerCase() === 'm') { tools(header.hidden); return; }
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault(); step(e.key === 'ArrowLeft' ? -1 : 1);
    }
  });
  new ResizeObserver(fit).observe(view);
  showPage();
})();
