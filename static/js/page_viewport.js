function fitPageViewport(img, view, box) {
  const scale = Math.min(view.clientWidth / (box.w * img.naturalWidth),
    view.clientHeight / (box.h * img.naturalHeight));
  img.style.setProperty('--guided-width', (img.naturalWidth * scale) + 'px');
  img.style.setProperty('--guided-height', (img.naturalHeight * scale) + 'px');
  img.style.setProperty('--guided-left', (-100 * (box.x + box.w / 2)) + '%');
  img.style.setProperty('--guided-top', (-100 * (box.y + box.h / 2)) + '%');
  img.style.setProperty('--guided-clip', [box.y, 1 - box.x - box.w, 1 - box.y - box.h, box.x]
    .map(value => Math.max(0, value) * 100 + '%').join(' '));
  view.classList.add('guided-crop');
}
