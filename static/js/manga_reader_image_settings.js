function bindMangaImageSettings(settings, saveSettings) {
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
    const filter = adjusted ? `${color} invert(${invert.checked ? 1 : 0})` : 'none';
    document.body.style.setProperty('--manga-image-filter', filter);
    // The transparent part of a lens crop shows the unfiltered matte behind the canvas.
    document.body.toggleAttribute('data-image-adjusted', adjusted);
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
  invert.checked = settings.imageInvert === true;
  invert.addEventListener('change', save);
  reset.addEventListener('click', () => {
    for (const {input} of sliders) input.value = input.defaultValue;
    invert.checked = false;
    save();
  });
  apply();
}
