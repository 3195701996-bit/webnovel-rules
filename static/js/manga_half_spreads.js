// A joined screen can represent either original page in a deep link or bookmark.
function mangaOriginalSlot(images, numbers, original) {
  const joined = images.findIndex(e => e.joined_first &&
    (e.joined_first === original || e.joined_first + 1 === original));
  if (joined >= 0) {
    numbers[joined] = original;
    return joined;
  }
  return numbers ? numbers.indexOf(original) : original - 1;
}

function bindHalfSpreads() {
  const trigger = document.getElementById('half-open');
  if (SOURCE !== 'local_cbz') return;
  trigger.hidden = false;
  const dialog = document.getElementById('half-spreads');
  const first = dialog.querySelector('input');
  const side = dialog.querySelector('select');
  const status = dialog.querySelector('[role=status]');
  const save = dialog.querySelector('.join-save');
  const remove = dialog.querySelector('.join-remove');
  const previews = [...dialog.querySelectorAll('img')];
  let pages, original, count, base, generation;
  function refresh(resetSide) {
    const n = first.valueAsNumber;
    const valid = Number.isSafeInteger(n) && n >= 1 && n < count;
    const old = pages.find(e => e.joined_first === n);
    if (resetSide) side.value = old?.first_side || (pages.rtl ? 'right' : 'left');
    save.disabled = !valid;
    remove.hidden = !old;
    status.textContent = valid ? '' : '请选择本章内相邻的两页。';
    previews.forEach((img, i) => {
      const page = n + (side.value === 'left' ? i : 1 - i);
      if (valid) img.src = base + '/img/' + (page - 1) + '?catalog=local';
      else img.removeAttribute('src');
      img.alt = valid ? '原第 ' + page + ' 页' : '';
      img.nextElementSibling.textContent = img.alt;
    });
  }
  trigger.onclick = () => {
    if (loading || !_curChId || !window._curImgs?.length) return;
    pages = window._curImgs;
    const slot = settings.mode === 'scroll' ? currentPage() - 1 : _pageIdx;
    original = pages.pageNumbers?.[slot] ?? slot + 1;
    count = new Set(pages.pageNumbers).size + pages.filter(e => e.joined_first).length;
    first.max = count - 1;
    first.value = pages[slot]?.joined_first || Math.max(1, Math.min(original, count - 1));
    base = chapterManifestUrl(_curChId).split('/urls?')[0];
    generation = _curGen;
    toggleSettings(false);
    refresh(true);
    dialog.showModal();
  };
  first.oninput = () => refresh(true);
  side.onchange = () => refresh(false);
  dialog.addEventListener('cancel', event => {
    if (dialog.querySelector('fieldset').disabled) event.preventDefault();
  });
  dialog.querySelector('.join-close').onclick = () => dialog.close();
  async function apply(order) {
    const n = first.valueAsNumber;
    const previous = pages.find(e => e.joined_first === n)?.first_side ?? null;
    const fieldset = dialog.querySelector('fieldset');
    fieldset.disabled = true;
    try {
      await requestJSON(base + '/half-spreads', {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({first:n, side:order, previous})});
      dialog.close();
      if (generation === _curGen) {
        pg0 = original;
        await gotoChapter(chIdx, false);
      }
    } catch (err) {
      status.textContent = err.message || '保存失败，可以重试';
    } finally { fieldset.disabled = false; }
  }
  save.onclick = () => apply(side.value);
  remove.onclick = () => apply('remove');
}
