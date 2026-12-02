// Decide from actual adjacent catalog rows. A filtered row index or an opaque ID
// cannot establish an episode number.
const mangaChapterGap = (() => {
  const extra = /番外|特別|特别|附录|附錄|外传|外傳|序章|后记|後記|extra|special|omake/i;
  const volume = /^(第\s*[0-9一二三四五六七八九十百零〇]+\s*[卷巻]|vol(?:ume)?\.?\s*\d+)\s*[:·/-]?\s*/i;
  const episode = /^(?:第\s*(\d{1,8})\s*[话話章回集]|(?:ch(?:apter)?\.?|episode)\s*(\d{1,8})|(\d{1,8}))(?:\s*[:：]\s*.+|\s+[^\d\s.–—~\/-].*)?$/i;
  function ordinal(row) {
    if (!row?.id || !row.name) return null;
    const name = row.name.normalize('NFKC').trim();
    const group = (row.group || '').normalize('NFKC').trim();
    if (extra.test(name) || extra.test(group)) return null;
    const prefix = name.match(volume);
    const match = name.slice(prefix?.[0].length || 0).match(episode);
    return match && {group, volume:(prefix?.[1] || '').toLowerCase().replace(/\s+/g, ''),
      n:Number(match[1] || match[2] || match[3])};
  }
  return (rows, from, to) => {
    if (from < 0 || to >= rows.length || from >= to) return null;
    let a = ordinal(rows[from]);
    for (let i = from + 1; i <= to; i++) {
      const b = ordinal(rows[i]);
      if (a && b && a.group === b.group && a.volume === b.volume && b.n > a.n + 1)
        return a.n + 2 === b.n ? String(a.n + 1) : (a.n + 1) + '–' + (b.n - 1);
      a = b;
    }
    return null;
  };
})();
