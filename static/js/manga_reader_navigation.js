// Reserve space at the end of the chapter for fixed controls that cover the
// navigation. Image boxes and page offsets above the navigation stay in flow.
(() => {
  const stage = document.getElementById('stage');
  const bar = document.getElementById('reader-bottom');
  const auto = document.querySelector('.auto-read-control');
  const gap = 12;

  function updateClearance() {
    const nav = stage.querySelector('.ch-nav');
    if (!nav) return;
    const barShown = !bar.classList.contains('hidden');
    // The bar slides into view. Measure its resting position, even mid-transition.
    let clearance = barShown ? bar.offsetHeight + parseFloat(getComputedStyle(bar).bottom) + gap : 0;
    if (auto && (barShown || getComputedStyle(auto).opacity !== '0')) {
      const floating = auto.getBoundingClientRect();
      const overlaps = Array.from(nav.children).some(item => {
        const r = item.getBoundingClientRect();
        return r.width && r.left < floating.right && r.right > floating.left;
      });
      if (overlaps) clearance = Math.max(clearance, innerHeight - floating.top + gap);
    }
    const value = Math.ceil(clearance) + 'px';
    if (stage.style.getPropertyValue('--chapter-nav-clearance') === value) return;
    const root = document.documentElement;
    const atEnd = innerHeight + scrollY >= root.scrollHeight - 1;
    stage.style.setProperty('--chapter-nav-clearance', value);
    // Opening the controls at the very end can lengthen the footer. Keep the
    // chapter actions in view without scrolling a reader who is mid-page.
    if (atEnd && innerHeight + scrollY < root.scrollHeight - 1) {
      window.scrollTo({top: root.scrollHeight, behavior: 'instant'});
    }
  }

  const changes = new MutationObserver(updateClearance);
  changes.observe(bar, {attributes:true, attributeFilter:['class']});
  changes.observe(stage, {childList:true});
  const sizes = new ResizeObserver(() => requestAnimationFrame(updateClearance));
  sizes.observe(stage);
  sizes.observe(bar);
  if (auto) {
    sizes.observe(auto);
    changes.observe(auto, {subtree:true, childList:true, attributes:true, attributeFilter:['aria-pressed']});
  }
})();
