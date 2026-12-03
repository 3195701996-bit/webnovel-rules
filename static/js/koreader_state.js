// KOReader's data-only dump. Keep token offsets so notes, page crops and unknown
// settings survive an export byte-for-byte. Never evaluate a Lua expression.
const KOReaderState = (() => {
  const limit = 8 * 1024 * 1024;
  const numeric = /^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/;
  function parse(text) {
    const tokens = /\s+|--[^\r\n]*|"(?:[^"\\]|\\[\s\S])*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[A-Za-z_]\w*|[{}[\]=,;]/y;
    const fields = new Map();
    let pos = 0, count = 0, token, from, end, separated;
    const invalid = () => { throw Error('无法识别 KOReader 状态。请选择由 KOReader 保存的 PDF 状态文件。'); };
    function advance() {
      do {
        if (pos === text.length) { token = null; return; }
        tokens.lastIndex = pos;
        const match = tokens.exec(text);
        if (!match || ++count > 850000) invalid();
        from = pos; token = match[0]; pos = tokens.lastIndex;
        if (/^--\[=*\[/.test(token)) invalid();
      } while (/^\s|^--/.test(token));
    }
    function take(value) { if (token !== value) invalid(); advance(); }
    function table(depth) {
      if (depth > 64) invalid();
      take('{');
      while (token !== '}') {
        let key;
        if (token === '[') {
          advance();
          if (token === null || (!token.startsWith('"') && !numeric.test(token))) invalid();
          if (depth === 0) {
            if (!/^"[^"\\]*"$/.test(token)) invalid();
            key = token.slice(1, -1);
            if (fields.has(key)) invalid();
          }
          advance(); take(']'); take('=');
        } else if (depth === 0) invalid();
        const start = from, first = token;
        if (token === '{') table(depth + 1);
        else if (token !== null && (token.startsWith('"') || numeric.test(token) ||
                 ['true','false','nil'].includes(token))) advance();
        else invalid();
        if (key !== undefined) fields.set(key, {start, raw:first});
        if (depth === 0) separated = token === ',' || token === ';';
        if (token === ',' || token === ';') advance();
        else if (token !== '}') invalid();
      }
      if (depth === 0) end = from;
      advance();
    }
    if (text.length > limit) invalid();
    advance(); take('return'); table(0);
    if (token !== null) invalid();
    return {fields, end, separated};
  }

  function inspect(text, path, sha, edition) {
    const {fields, end, separated} = parse(text);
    const raw = key => fields.get(key)?.raw;
    function string(key) {
      const value = raw(key);
      if (!value?.startsWith('"')) return '';
      return value.slice(1, -1).replace(/\\(["\\])/g, '$1');
    }
    const devicePath = string('doc_path').replaceAll('\\', '/');
    const page = Number(raw('last_page')), pages = Number(raw('doc_pages'));
    const marked = string('webnovel_pdf_sha256');
    if (!(devicePath === path || devicePath.endsWith('/' + path)) ||
        string('partial_md5_checksum') !== edition.partial_md5 || pages !== edition.pages ||
        (fields.has('webnovel_pdf_sha256') && marked !== sha)) {
      throw Error('版本或目录不符。请从设备复制同一目录的 PDF 和对应的 .sdr 文件夹，并保留原目录名称。');
    }
    const percent = raw('percent_finished');
    if (!Number.isSafeInteger(page) || page < 1 || page > pages ||
        !numeric.test(percent || '') || Number(percent) < 0 || Number(percent) > 1) {
      throw Error('设备的原页或进度字段无效。请重新打开此 PDF 后关闭并保存。');
    }
    return {fields, end, separated, page, pages, devicePath, receipt:string('webnovel_exchange_id')};
  }

  function exported(text, state, page, sha, receipt) {
    if (!Number.isSafeInteger(page) || page < 1 || page > state.pages ||
        !/^[a-f0-9]{64}$/.test(sha) || !/^[a-f0-9-]{36}$/.test(receipt)) throw Error('导出参数无效');
    const changes = [], additions = [];
    function set(key, literal) {
      const token = state.fields.get(key);
      if (token) {
        if (token.raw === '{') throw Error('状态字段类型不符');
        changes.push([token.start, token.start + token.raw.length, literal]);
      } else additions.push('    ["' + key + '"] = ' + literal + ',\n');
    }
    if (page !== state.page) {
      set('last_page', String(page));
      set('percent_finished', String(page / state.pages));
    }
    set('webnovel_pdf_sha256', '"' + sha + '"');
    set('webnovel_exchange_id', '"' + receipt + '"');
    if (additions.length) {
      // Lua permits omitting the separator after the last member.
      const separator = state.separated ? '' : ',';
      changes.push([state.end, state.end, separator + '\n' + additions.join('')]);
    }
    for (const [start, stop, value] of changes.sort((a,b) => b[0] - a[0])) {
      text = text.slice(0, start) + value + text.slice(stop);
    }
    return text;
  }

  function conflict(last, state, digest, localPage) {
    if (!last) return '';
    if (last.superseded.includes(digest) || (last.receipt && state.receipt !== last.receipt)) {
      return '这可能是晚到的旧副本，或上次导出的文件尚未放回设备。';
    }
    if (state.page !== last.page && localPage != null && localPage !== last.page && localPage !== state.page) {
      return '自上次交换后，两端都改变了原页。';
    }
    return '';
  }
  return {inspect, exported, conflict, limit};
})();
if (typeof module !== 'undefined') module.exports = KOReaderState;
