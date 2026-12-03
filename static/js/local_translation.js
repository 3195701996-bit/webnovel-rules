// Direct models and the supported English pivot are shared by all reader surfaces.
export function modelPairs(from, to) {
  const pair = from + to;
  if (['enzh', 'zhen', 'enfr'].includes(pair)) return [pair];
  if (pair === 'zhfr') return ['zhen', 'enfr'];
  throw Error('没有可用的本地语言包组合');
}

// Each session owns its model buffers and can stop inference immediately when the reader closes.
export class LocalTranslator {
  constructor() {
    this.worker = new Worker('/static/vendor/bergamot/worker/translator-worker.js');
    this.pending = new Map();
    this.sequence = 0;
    this.controller = new AbortController();
    this.worker.onmessage = ({data}) => {
      const call = this.pending.get(data.id);
      if (!call) return;
      this.pending.delete(data.id);
      if (data.error) call.reject(Error('本机翻译引擎无法处理这段文本'));
      else call.resolve(data.result);
    };
    this.worker.onerror = () => this.close(Error('此设备无法运行本地翻译引擎'));
  }

  call(name, args, transfer = []) {
    if (this.controller.signal.aborted) return Promise.reject(this.controller.signal.reason);
    const id = ++this.sequence;
    return new Promise((resolve, reject) => {
      this.pending.set(id, {resolve, reject});
      this.worker.postMessage({id, name, args}, transfer);
    });
  }

  async prepare(pairs, inventory) {
    await this.call('initialize', [{}]);
    this.models = [];
    for (const pair of pairs) {
      const parts = {};
      await Promise.all(inventory[pair].parts.map(async part => {
        const res = await fetch('/api/translation-models/' + pair + '/' + part, {signal:this.controller.signal});
        if (!res.ok) throw Error('语言包不可用，请重新安装');
        parts[part] = await res.arrayBuffer();
      }));
      const model = {from:pair.slice(0, 2), to:pair.slice(2)};
      await this.call('loadTranslationModel', [model, {model:parts.model, shortlist:parts.lex,
        vocabs:parts.vocab ? [parts.vocab] : [parts.srcvocab, parts.trgvocab]}], Object.values(parts));
      this.models.push(model);
    }
  }

  async translate(lines) {
    const result = await this.call('translate', [{models:this.models, texts:lines.map(text => ({text, html:false, qualityScores:false}))}]);
    return result.map(row => row.target.text);
  }

  close(reason = new DOMException('翻译已取消', 'AbortError')) {
    this.controller.abort(reason);
    this.worker.terminate();
    for (const call of this.pending.values()) call.reject(reason);
    this.pending.clear();
  }
}
