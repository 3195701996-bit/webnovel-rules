function bindMangaImageSettings(settings, saveSettings, paletteBookKey) {
  const palette = document.getElementById('image-palette');
  const inkStops = new Map([
    ['cyanotype', [0x08172f, 0x163962, 0x337b9f, 0x8dbcca, 0xf6f1df]],
    ['amber', [0x211526, 0x60334b, 0xa3584a, 0xe0a261, 0xfff2cb]],
    ['jade', [0x10252c, 0x255549, 0x59916b, 0xadca9d, 0xf5f1da]],
  ]);
  function applyInk() {
    const stops = inkStops.get(palette.value);
    if (!stops) return;
    for (const [channel, shift] of [['r', 16], ['g', 8], ['b', 0]]) {
      const values = stops.map(rgb => ((rgb >> shift) & 255) / 255);
      document.getElementById('image-ink-' + channel).setAttribute('tableValues', values.join(' '));
    }
  }
  function saveInk() {
    if (paletteBookKey) {
      try {
        if (palette.value) localStorage.setItem(paletteBookKey, palette.value);
        else localStorage.removeItem(paletteBookKey);
      } catch (_) { /* Display controls also work with storage disabled. */ }
    }
    applyInk();
    apply();
  }
  const contrast = document.getElementById('image-contrast');
  const saturation = document.getElementById('image-saturation');
  const invert = document.getElementById('image-invert');
  const reset = document.getElementById('image-reset');
  const sliders = [
    {input:contrast, value:document.getElementById('image-contrast-value'), key:'imageContrast'},
    {input:saturation, value:document.getElementById('image-saturation-value'), key:'imageSaturation'},
  ];

  function apply() {
    for (const {input, value, key} of sliders) {
      settings[key] = input.valueAsNumber;
      value.textContent = input.value + '%';
      input.setAttribute('aria-valuetext', value.textContent);
    }
    settings.imageInvert = invert.checked;
    const adjusted = contrast.valueAsNumber !== 100 || saturation.valueAsNumber !== 100 || invert.checked;
    const contrastFilter = `contrast(${contrast.value}%)`;
    const saturationFilter = `saturate(${saturation.value}%)`;
    // Shrink contrast before saturation, expand it afterwards to avoid intermediate channel clipping.
    const color = contrast.valueAsNumber >= 100
      ? `${saturationFilter} ${contrastFilter}`
      : `${contrastFilter} ${saturationFilter}`;
    const filters = [];
    if (inkStops.has(palette.value)) filters.push('url("#reader-ink-palette")');
    if (adjusted) filters.push(`${color} invert(${invert.checked ? 1 : 0})`);
    const filter = filters.join(' ') || 'none';
    document.body.style.setProperty('--manga-image-filter', filter);
    // The transparent part of a lens crop shows the unfiltered matte behind the canvas.
    document.body.toggleAttribute('data-image-adjusted', filter !== 'none');
  }

  function save() {
    apply();
    saveSettings();
  }
  for (const {input, key} of sliders) {
    // Native range inputs clamp to their bounds. Invalid or missing preferences use the original image.
    input.value = Number.isFinite(settings[key]) ? Math.round(settings[key]) : input.defaultValue;
    input.addEventListener('input', save);
    document.getElementById(input.id + '-reset').addEventListener('click', () => {
      input.value = input.defaultValue;
      save();
    });
  }
  let storedInk;
  try { if (paletteBookKey) storedInk = localStorage.getItem(paletteBookKey); } catch (_) {}
  palette.value = inkStops.has(storedInk) ? storedInk : '';
  applyInk();
  palette.addEventListener('change', saveInk);
  invert.checked = settings.imageInvert === true;
  invert.addEventListener('change', save);
  reset.addEventListener('click', () => {
    for (const {input} of sliders) input.value = input.defaultValue;
    invert.checked = false;
    palette.value = '';
    saveInk();
    saveSettings();
  });
  apply();
}
