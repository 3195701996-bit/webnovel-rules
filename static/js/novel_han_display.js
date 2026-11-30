// Apply the local OpenCC word and character dictionaries to display text only.
window.NovelHanDisplay = (() => {
  const pending = new Map();
  const original = text => text;

  async function build(table) {
    const words = new Map();
    const longest = new Uint16Array(65536);
    let lastYield = performance.now();
    for (const row of table.split(/\r?\n/)) {
      if (!row) continue;
      const tab = row.indexOf('\t');
      if (tab < 1) throw new Error('字形词典格式有误');
      const source = row.slice(0, tab);
      const alternatives = row.slice(tab + 1);
      const space = alternatives.indexOf(' ');
      const target = space < 0 ? alternatives : alternatives.slice(0, space);
      // Reading anchors use Unicode characters. Regional rewrites of different
      // lengths belong to a different display mode with its own offset mapping.
      if (!target || Array.from(source).length !== Array.from(target).length) continue;
      words.set(source, target);
      const first = source.charCodeAt(0);
      longest[first] = Math.max(longest[first], source.length);
      if (words.size % 512 === 0 && performance.now() - lastYield > 12) {
        await new Promise(resolve => setTimeout(resolve, 0));
        lastYield = performance.now();
      }
    }
    if (!words.size) throw new Error('字形词典为空');
    return text => {
      let changed = '', unchangedFrom = 0;
      for (let at = 0; at < text.length;) {
        const longestAt = Math.min(longest[text.charCodeAt(at)], text.length - at);
        let length = longestAt;
        for (; length > 0; length--) {
          const key = text.slice(at, at + length);
          const value = words.get(key);
          if (value === undefined) continue;
          if (key !== value) {
            changed += text.slice(unchangedFrom, at) + value;
            unchangedFrom = at + length;
          }
          break;
        }
        at += length || (text.codePointAt(at) > 0xffff ? 2 : 1);
      }
      return unchangedFrom ? changed + text.slice(unchangedFrom) : text;
    };
  }

  async function load(mode) {
    if (mode === 'original') return original;
    if (mode !== 's2t' && mode !== 't2s') throw new Error('未知的字形选项');
    if (!pending.has(mode)) {
      const table = fetch('/api/reader/han/' + mode + '.tsv')
        .then(response => {
          if (!response.ok) throw new Error('本机字形词典读取失败');
          return response.text();
        }).then(build).catch(error => {
          pending.delete(mode);
          throw error;
        });
      pending.set(mode, table);
    }
    return pending.get(mode);
  }

  return {load};
})();
