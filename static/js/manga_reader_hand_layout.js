// The existing toolbar listeners, settings panel, progress and gamepad targets travel with their nodes.
function bindMangaHandLayout(settings, saveSettings, arrangeToolbar) {
  const hand = document.getElementById('toolbar-hand');
  const density = document.getElementById('toolbar-density');
  const bottom = document.getElementById('reader-bottom');
  const toc = document.querySelector('.toc-btn');
  const wrap = document.querySelector('.settings-wrap');
  const progress = bottom.querySelector('.reader-progress');
  const body = document.body;
  const viewport = window.visualViewport;

  function fitViewport() {
    // Font scaling changes the top bar's height even without a window resize.
    document.documentElement.style.setProperty('--reader-toolbar-space',
      (document.getElementById('reader-top').offsetHeight + 16) + 'px');
    if (!body.dataset.readerHand) return;
    const width = viewport?.width ?? innerWidth;
    const height = viewport?.height ?? innerHeight;
    const left = viewport?.offsetLeft ?? 0;
    const top = viewport?.offsetTop ?? 0;
    body.toggleAttribute('data-hand-pinched', Boolean(viewport && viewport.scale !== 1));
    body.style.setProperty('--hand-view-width', width + 'px');
    body.style.setProperty('--hand-view-height', height + 'px');
    body.style.setProperty('--hand-left', left + 'px');
    body.style.setProperty('--hand-right', Math.max(0, innerWidth - width - left) + 'px');
    body.style.setProperty('--hand-bottom', Math.max(0, innerHeight - height - top) + 'px');
    body.style.setProperty('--hand-dock-height', bottom.offsetHeight + 'px');
  }

  function apply() {
    const enabled = hand.value !== 'system';
    const focused = document.activeElement;
    if (enabled) {
      body.dataset.readerHand = hand.value;
      bottom.dataset.density = density.value;
      if (wrap.parentElement !== bottom) {
        bottom.prepend(progress, toc);
        bottom.append(wrap);
      }
      fitViewport();
    } else {
      delete body.dataset.readerHand;
      body.removeAttribute('data-hand-pinched');
      delete bottom.dataset.density;
      if (wrap.parentElement === bottom) {
        document.getElementById('ttl').after(toc);
        document.getElementById('reader-top').append(wrap);
        document.getElementById('reader-prev-page').after(progress);
        arrangeToolbar();
      }
    }
    document.getElementById('toolbar-density-row').hidden = !enabled;
    if (focused === hand && document.activeElement !== hand) hand.focus({preventScroll:true});
  }

  hand.value = ['left', 'right'].includes(settings.toolbarHand) ? settings.toolbarHand : 'system';
  density.value = settings.toolbarDensity === 'compact' ? 'compact' : 'normal';
  for (const control of [hand, density]) {
    control.addEventListener('change', () => {
      settings.toolbarHand = hand.value;
      settings.toolbarDensity = density.value;
      saveSettings();
      apply();
    });
  }

  // Pin the chosen edge to the visible reading area, including a panned pinch-zoom viewport.
  viewport?.addEventListener('resize', fitViewport);
  viewport?.addEventListener('scroll', fitViewport);
  window.addEventListener('resize', fitViewport);
  new ResizeObserver(fitViewport).observe(bottom);
  new ResizeObserver(fitViewport).observe(document.getElementById('reader-top'));
  apply();
}
