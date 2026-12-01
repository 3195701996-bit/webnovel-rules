// Local name preferences operate on original Unicode text. DOM offsets below
// are UTF-16 boundaries; the API's character numbers are counted on the source.
const NovelNameAliases = (() => {
  const limit = 32;
  const defaults = () => ({enabled:true, rules:[]});

  function fieldError(value) {
    if (typeof value !== 'string' || !/[^\p{White_Space}]/u.test(value)) return '不能为空或全为空白。';
    if (/[\x00-\x1f\x7f\u0085\u2028\u2029\uD800-\uDFFF]/u.test(value))
      return '须为单行，且只能包含有效文字。';
    if (value.length > 160 || Array.from(value).length > 80) return '最多 80 个字符。';
    return '';
  }

  function validate(state, labels = ['原文名称', '显示名称']) {
    if (typeof state?.enabled !== 'boolean' || !Array.isArray(state.rules)) throw Error('规则格式无效。');
    if (state.rules.length > limit) throw Error('每本书最多保存 32 条规则。');
    const seen = new Set();
    for (const rule of state.rules) {
      if (typeof rule?.enabled !== 'boolean') throw Error('规则格式无效。');
      for (const [key, label] of [['source', labels[0]], ['display', labels[1]]]) {
        const error = fieldError(rule[key]);
        if (error) throw Error(label + error);
      }
      if (seen.has(rule.source)) throw Error('此' + labels[0] + '已有规则。');
      seen.add(rule.source);
    }
    return state;
  }

  function activeRules(state) {
    return state.enabled ? state.rules.filter(r => r.enabled).map(({source, display}) => ({source, display})) : [];
  }

  // Most text has a one-to-one UTF-16 mapping. Record only atomic replacements
  // and Han characters whose source and display occupy different UTF-16 widths.
  function projector(rules, convert) {
    const byFirst = new Map();
    // At the same source position every shorter matching literal is a prefix.
    for (const rule of [...rules].sort((a, b) => b.source.length - a.source.length)) {
      const first = rule.source[0];
      if (!byFirst.has(first)) byFirst.set(first, []);
      byFirst.get(first).push(rule);
    }
    return function project(raw) {
      const changes = [];
      let text = '', copied = 0;
      function appendUnmatched(end) {
        if (end === copied) return;
        const original = raw.slice(copied, end);
        const shown = convert(original);
        if (original !== shown && /[\uD800-\uDBFF]/.test(original + shown)) {
          let i = copied, j = text.length;
          for (const char of shown) {
            const width = raw.codePointAt(i) > 0xffff ? 2 : 1;
            if (width !== char.length) changes.push({sourceStart:i, sourceEnd:i + width, displayStart:j, displayEnd:j + char.length});
            i += width;
            j += char.length;
          }
        }
        text += shown;
      }
      if (byFirst.size) {
        for (let i = 0; i < raw.length;) {
          const rule = byFirst.get(raw[i])?.find(r => raw.startsWith(r.source, i));
          if (rule) {
            appendUnmatched(i);
            changes.push({sourceStart:i, sourceEnd:i + rule.source.length,
              displayStart:text.length, displayEnd:text.length + rule.display.length});
            text += rule.display;
            i += rule.source.length;
            copied = i;
          } else i += raw.codePointAt(i) > 0xffff ? 2 : 1;
        }
      }
      appendUnmatched(raw.length);

      function map(index, toSource, end) {
        const from = toSource ? text : raw;
        index = Math.max(0, Math.min(from.length, index));
        if (/[\uDC00-\uDFFF]/.test(from.charAt(index))) index += end ? 1 : -1;
        const startKey = toSource ? 'displayStart' : 'sourceStart';
        const endKey = toSource ? 'displayEnd' : 'sourceEnd';
        const targetStart = toSource ? 'sourceStart' : 'displayStart';
        const targetEnd = toSource ? 'sourceEnd' : 'displayEnd';
        let lo = 0, hi = changes.length;
        while (lo < hi) {
          const mid = (lo + hi) >>> 1;
          if (changes[mid][endKey] <= index) lo = mid + 1;
          else hi = mid;
        }
        const span = changes[lo];
        if (span && index > span[startKey]) return span[end ? targetEnd : targetStart];
        const previous = changes[lo - 1];
        return index + (previous ? previous[targetEnd] - previous[endKey] : 0);
      }
      return {raw, text, sourceOffset:(i, end = false) => map(i, true, end),
        displayOffset:(i, end = false) => map(i, false, end)};
    };
  }
  return {defaults, validate, activeRules, projector};
})();

if (typeof module !== 'undefined' && module.exports) module.exports = NovelNameAliases;
