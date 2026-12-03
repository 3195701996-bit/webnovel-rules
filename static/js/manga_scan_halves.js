const scanSides = {left:'左半', right:'右半'};
function scanSideLabel(entry) {
  return entry?.scan_side ? ' · ' + scanSides[entry.scan_side] : '';
}
function scanAdjacentHalves(entries, index) {
  const left = entries[index - 1]?.scan_side, right = entries[index]?.scan_side;
  return (left === 'left' && right === 'right') || (left === 'right' && right === 'left');
}
function scanKey(original) {
  return 'scan-half:' + CID + ':' + chapters[chIdx]?.id + ':' + original;
}
function scanOriginalSlot(images, original) {
  const slot = mangaOriginalSlot(images, images.pageNumbers, original);
  if (slot < 0 || !images[slot]?.scan_side || globalThis.readerPrivate) return slot;
  const side = localStorage.getItem(scanKey(original));
  return images[slot + 1]?.scan_side === side && images.pageNumbers[slot + 1] === original ? slot + 1 : slot;
}
function rememberScanHalf(slot) {
  const images = window._curImgs;
  const side = images?.[slot - 1]?.scan_side;
  if (!images?.hasScanHalves || globalThis.readerPrivate || !images[slot - 1] || !_curChId) return;
  const page = images.pageNumbers[slot - 1];
  if (side) localStorage.setItem(scanKey(page), side);
  const url = new URL(location.href);
  if (url.searchParams.get('pg') !== String(page)) {
    url.searchParams.set('pg', page);
    history.replaceState(history.state, '', url);
  }
}
function bindScanHalves() {
  const trigger = document.querySelector('#scan-halves-open');
  if (!trigger || SOURCE !== 'local_cbz') return;
  trigger.hidden = false;
  const dialog = document.querySelector('#scan-halves'), el = selector => dialog.querySelector(selector);
  const seam = el('input'), order = el('select'), status = el('[role=status]'), field = el('fieldset');
  let original, side, base, data, generation;
  const annotate = () => {
    el('.seam').hidden = !data.eligible || !seam.validity.valid;
    el('.seam').style.left = (seam.valueAsNumber / data.width * 100) + '%';
  };
  function display(result) {
    data = result;
    seam.max = result.width - 1;
    seam.value = result.plan?.seam ?? Math.floor(result.width / 2);
    order.value = result.plan?.first ?? (window._curImgs.rtl ? 'right' : 'left');
    el('.scan-editor').hidden = !result.eligible;
    el('.remove').hidden = !result.plan;
    el('.mark').hidden = !side;
    el('.mark').textContent = (result.plan?.marks.includes(side) ? '移除' : '添加') + (scanSides[side] || '') + '书签';
    el('.scan-page').textContent = '原第 ' + original + ' 页 · ' + result.width + ' × ' + result.height +
      (side ? ' · ' + scanSides[side] : '') + (result.eligible ? '' : ' · 当前页不能分半');
    el('.scan-marks').replaceChildren();
    for (const mark of result.marks) {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'btn';
      button.textContent = '到原第 ' + mark.page + ' 页' + scanSides[mark.side] + '书签';
      button.onclick = () => reload(mark.page, mark.side);
      el('.scan-marks').append(button);
    }
    annotate();
  }
  async function reload(page, physical) {
    dialog.close();
    if (generation !== _curGen) return;
    pg0 = page;
    if (physical) localStorage.setItem(scanKey(page), physical);
    else localStorage.removeItem(scanKey(page));
    await gotoChapter(chIdx, false);
    syncReaderProgress();
  }
  async function save(action) {
    if (!data || generation !== _curGen || (action === 'split' && !seam.reportValidity())) return;
    field.disabled = true;
    try {
      const result = await requestJSON(base + '/scan-half/' + original, {method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action, previous:data.plan, first:order.value, seam:seam.valueAsNumber, side})});
      if (action === 'mark') display(result);
      else await reload(original, action === 'split' ? order.value : null);
    } catch (err) { status.textContent = err.message; }
    finally { field.disabled = false; }
  }
  seam.oninput = annotate;
  el('figure').onclick = event => {
    if (!data?.eligible || field.disabled) return;
    const rect = el('img').getBoundingClientRect();
    seam.value = Math.min(data.width - 1, Math.max(1, Math.round((event.clientX - rect.left) / rect.width * data.width)));
    annotate();
  };
  el('.apply').onclick = () => save('split');
  el('.remove').onclick = () => save('remove');
  el('.mark').onclick = () => save('mark');
  el('.close').onclick = () => dialog.close();
  trigger.onclick = async () => {
    if (loading || !_curChId) return;
    const slot = settings.mode === 'scroll' ? currentPage() - 1 : _pageIdx;
    const imgs = window._curImgs;
    original = imgs.pageNumbers?.[slot] ?? slot + 1;
    side = imgs[slot]?.scan_side;
    generation = _curGen;
    base = chapterManifestUrl(_curChId).split('/urls?')[0];
    el('img').src = base + '/img/' + (original - 1) + '?catalog=local';
    el('.export').href = base.split('/chapter/')[0] + '/scan-halves.cbz';
    toggleSettings(false);
    data = null; field.disabled = true; field.hidden = true; status.textContent = '正在读取原页…';
    dialog.showModal();
    try {
      const result = await requestJSON(base + '/scan-half/' + original);
      if (!dialog.open || generation !== _curGen) return;
      display(result);
      field.hidden = false; status.textContent = '';
    } catch (err) { status.textContent = err.message; }
    finally { field.disabled = false; }
  };
}
