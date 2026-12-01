// Each detail supplies an edition's local read-only route. Never use the display
// image URL here: on a search result or full catalog it may contact a source.
const detailAccent = (() => {
  const root = document.getElementById('shell-main');
  const picker = document.querySelector('.detail-accent-picker');
  const cover = picker.querySelector('[value="cover"]');
  const status = document.getElementById('detail-accent-status');
  const retry = document.getElementById('detail-accent-retry');
  const preference = 'detail_accent_mode';
  let source = '';
  let displayedAsset;
  let pending;

  function savedMode() {
    try { return localStorage.getItem(preference) === 'cover' ? 'cover' : 'fixed'; }
    catch { return 'fixed'; }
  }

  function sample(image) {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 32;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(image, 0, 0, 32, 32);
    const pixels = ctx.getImageData(0, 0, 32, 32).data;
    const buckets = new Map();
    for (let i = 0; i < pixels.length; i += 4) {
      if (pixels[i + 3] < 128) continue;
      const rgb = [pixels[i], pixels[i + 1], pixels[i + 2]];
      const key = rgb.map(channel => channel >> 5).join(',');
      const bucket = buckets.get(key) || {score:0, count:0, sum:[0, 0, 0]};
      // Let ink/white margins contribute without drowning out the cover art.
      bucket.score += Math.max(...rgb) - Math.min(...rgb) < 24 ? 0.35 : 1;
      bucket.count++;
      rgb.forEach((channel, index) => { bucket.sum[index] += channel; });
      buckets.set(key, bucket);
    }
    const best = [...buckets.values()].sort((a, b) => b.score - a.score)[0];
    if (!best) throw new Error('封面没有可用像素');
    return best.sum.map(channel => Math.round(channel / best.count));
  }

  function luminance(rgb) {
    const linear = rgb.map(channel => {
      const value = channel / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
  }

  function tone(rgb, light) {
    let result = rgb;
    // Keep the original hue when it already reads well on the target surface.
    while (light ? luminance(result) < 0.60 : luminance(result) > 0.11) {
      result = result.map(c => Math.round(c * 0.88 + (light ? 255 : 0) * 0.12));
    }
    return result;
  }

  async function apply(refresh = false) {
    pending?.abort();
    root.removeAttribute('data-cover-accent');
    retry.hidden = true;
    status.textContent = '';
    if (!cover.checked) return;
    if (!source) {
      status.textContent = '暂无本地封面，使用固定配色。';
      return;
    }
    const controller = new AbortController();
    pending = controller;
    let objectURL;
    try {
      status.textContent = '正在读取本地封面…';
      let image = refresh ? null : displayedAsset;
      if (!image) {
        const response = await fetch(source, {signal:controller.signal, mode:'same-origin',
          redirect:'error', cache:refresh ? 'reload' : 'no-cache'});
        if (!response.ok || response.status === 204) throw new Error('无可用封面');
        objectURL = URL.createObjectURL(await response.blob());
        image = new Image();
        image.src = objectURL;
      }
      await image.decode();
      if (controller.signal.aborted) return;
      const rgb = sample(image);
      root.style.setProperty('--cover-sample', 'rgb(' + rgb.join(',') + ')');
      root.style.setProperty('--cover-ink', 'rgb(' + tone(rgb, false).join(',') + ')');
      root.style.setProperty('--cover-light', 'rgb(' + tone(rgb, true).join(',') + ')');
      root.setAttribute('data-cover-accent', '');
      status.textContent = '';
    } catch {
      if (controller.signal.aborted) return;
      status.textContent = '本地封面暂不可用，已使用固定配色。';
      retry.hidden = false;
    } finally {
      if (objectURL) URL.revokeObjectURL(objectURL);
    }
  }

  function restoreMode() {
    picker.querySelector('[value="' + savedMode() + '"]').checked = true;
  }
  restoreMode();
  picker.addEventListener('change', () => {
    try { localStorage.setItem(preference, cover.checked ? 'cover' : 'fixed'); } catch {}
    apply();
  });
  retry.addEventListener('click', () => { cover.focus(); apply(true); });
  window.addEventListener('storage', event => {
    if (event.key === preference || event.key === null) {
      restoreMode();
      apply();
    }
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) { restoreMode(); apply(); }
  });
  return {
    setSource(path, image = null) {
      source = path;
      displayedAsset = image;
      apply();
    }
  };
})();
