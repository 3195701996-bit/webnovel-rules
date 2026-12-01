/* Measure using the same font that draws the final PNG. Keep only the current bitmap. */
const annotationCard = (() => {
  const width = 1080, height = 1350, inset = 76;
  const textWidth = width - 2 * inset, bottom = height - 122;
  const fonts = {
    title: ['600 36px system-ui, sans-serif', 56, '#213d46'],
    chapter: ['30px system-ui, sans-serif', 48, '#46636b'],
    quote: ['50px Georgia, "Songti SC", "Noto Serif CJK SC", serif', 78, '#1d3137'],
    note: ['36px system-ui, sans-serif', 58, '#29413b'],
    label: ['600 28px system-ui, sans-serif', 48, '#46636b']
  };
  const accents = {yellow:'#c4922e', green:'#407e6b', blue:'#49789b', rose:'#a96575'};
  const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, {granularity:'grapheme'}) : null;
  const words = segmenter && new Intl.Segmenter(undefined, {granularity:'word'});

  function layout(book, item) {
    const context = document.createElement('canvas').getContext('2d');
    let page = [], y = inset;
    const pages = [page];

    function appendLine(text, style) {
      const lineHeight = fonts[style][1];
      if (y + lineHeight > bottom) { page = []; pages.push(page); y = inset; }
      page.push({text, style, y});
      y += lineHeight;
    }
    function paragraph(text, style) {
      context.font = fonts[style][0];
      for (const block of text.split(/\r\n?|\n/)) {
        let line = '';
        for (const word of words ? words.segment(block) : [block]) {
          const token = typeof word === 'string' ? word : word.segment;
          if (context.measureText(line + token).width <= textWidth) { line += token; continue; }
          if (line && context.measureText(token).width <= textWidth && /^[a-zA-Z0-9]/.test(token)) {
            appendLine(line, style); line = token; continue;
          }
          const units = segmenter ? segmenter.segment(token) : token;
          for (const unit of units) {
            const char = typeof unit === 'string' ? unit : unit.segment;
            if (line && context.measureText(line + char).width > textWidth) {
              appendLine(line, style); line = '';
            }
            line += char;
          }
        }
        appendLine(line, style);
      }
    }
    paragraph(book, 'title');
    paragraph(item.title, 'chapter');
    y += 30;
    paragraph(item.quote, 'quote');
    if (item.note) { y += 28; paragraph('我的想法', 'label'); paragraph(item.note, 'note'); }
    return pages;
  }

  function png(pages, index, color) {
    const canvas = document.createElement('canvas');
    const last = pages[index][pages[index].length - 1];
    canvas.width = width;
    canvas.height = pages.length === 1 ? Math.max(420, last.y + fonts[last.style][1] + inset) : height;
    const c = canvas.getContext('2d');
    c.fillStyle = '#fcfaf4'; c.fillRect(0, 0, width, height);
    c.fillStyle = accents[color] || accents.yellow; c.fillRect(inset, 40, 64, 7);
    c.textBaseline = 'top';
    for (const line of pages[index]) {
      c.font = fonts[line.style][0]; c.fillStyle = fonts[line.style][2];
      c.fillText(line.text, inset, line.y, textWidth);
    }
    if (pages.length > 1) {
      c.fillStyle = '#d5d9cf'; c.fillRect(inset, bottom + 30, textWidth, 2);
      c.font = '28px system-ui, sans-serif'; c.fillStyle = '#46636b'; c.textAlign = 'right';
      c.fillText((index + 1) + ' / ' + pages.length, width - inset, bottom + 50);
    }
    return new Promise((resolve, reject) => canvas.toBlob(blob => {
      if (blob) resolve(blob);
      else reject(new Error('浏览器无法生成 PNG 图像'));
    }, 'image/png'));
  }
  return {layout, png};
})();
