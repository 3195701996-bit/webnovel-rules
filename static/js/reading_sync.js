(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const api = '/api/reading-sync';
  const mobile = new URLSearchParams(location.search).has('mobile');
  let works = [], review, selectedFile, busy = false;
  async function call(url, data) {
    const res = await fetch(url, {cache:'no-store', ...(data === undefined ? {} : {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
    })});
    const body = await res.json();
    if (!res.ok || body.error) throw Error(body.error || '读取失败');
    return body;
  }
  async function run(fn) {
    if (busy) return;
    busy = true;
    const fields = [...document.querySelectorAll('button,select,input')];
    fields.forEach(f => f.disabled = true);
    try { await fn(); }
    catch (e) { reset(); el('status').textContent = e.message; }
    finally { fields.forEach(f => f.disabled = false); busy = false; }
  }
  function reset() { review = null; selectedFile = null; el('review').hidden = true; }
  function work() {
    const w = works[el('work').value];
    if (!w) throw Error('请先在本机书库加入作品');
    return {kind:w.kind,key:w.key,source:w.source};
  }
  async function refresh() {
    const s = await call(api);
    el('device').value = s.device || (mobile ? '我的手机' : '我的电脑');
    el('secret').value = ''; el('key').value = ''; el('key-box').hidden = true;
    el('key-row').hidden = s.unlocked;
    el('secret').required = s.configured && !s.unlocked;
    el('secret').placeholder = s.configured ? '输入本书库原有的个人密钥' : '首次使用可留空，由本机生成';
    el('disable').hidden = el('reveal').hidden = el('files').hidden = !s.enabled;
    el('enable').textContent = s.enabled ? '保存本机名称' : '启用私人备份';
    if (s.enabled) {
      const [n,m] = await Promise.all([call('/api/books'), call('/api/manga/library')]);
      works = [...n.books.map(b => ({kind:'novel',key:b.key,source:'',title:b.name})),
        ...m.comics.map(b => ({kind:'manga',key:b.comic_id,source:b.source,title:b.title || b.comic_id}))];
      el('work').replaceChildren(...works.map((w,i) => new Option(w.title + ' · ' + (w.source || '小说') + ' / ' + w.key,i)));
    }
  }
  el('config').onsubmit = e => { e.preventDefault(); run(async () => {
    const generated = !el('secret').value && !el('key-row').hidden;
    await call(api+'/settings',{enabled:true,device:el('device').value,secret:el('secret').value});
    reset(); await refresh();
    if (generated) {
      el('key').value = (await call(api+'/key', {})).secret;
      el('key-box').hidden = false;
    }
    el('status').textContent = generated ? '已启用。请先单独保存本机生成的密钥，以便在本人设备上打开备份。' : '已启用本机私人备份';
  }); };
  el('disable').onclick = () => run(async () => {
    await call(api+'/settings',{enabled:false}); reset(); el('archive').value = '';
    await refresh(); el('status').textContent = '已停用';
  });
  el('reveal').onclick = () => run(async () => {
    const show = el('key-box').hidden;
    el('key').value = show ? (await call(api+'/key',{})).secret : '';
    el('key-box').hidden = !show;
  });
  window.addEventListener('pagehide', () => { el('key').value=''; el('key-box').hidden=true; });
  el('work').onchange = el('archive').onchange = reset;
  el('export').onclick = () => run(async () => {
    const w = work();
    if (mobile && navigator.userAgent.includes('; wv)')) {
      location.href = '/settings/reading-sync/save?' + new URLSearchParams(w);
      return;
    }
    const result = await call(api+'/export',{work:w});
    const file = new Blob([result.archive],{type:'application/octet-stream'});
    const url = URL.createObjectURL(file);
    const a = document.createElement('a'); a.href = url; a.download = '私人阅读记录.wrreading';
    a.click(); setTimeout(() => URL.revokeObjectURL(url),30000);
    el('status').textContent = '已生成私人备份文件';
  });
  async function preview(mapping = {}) {
    reset();
    const file = el('archive').files[0];
    if (!file || file.size > 12 * 1024 * 1024) throw Error('请选择 12 MiB 以内的私人阅读备份');
    const raw = await file.text();
    const r = await call(api+'/preview',{work:work(), archive:raw,...mapping});
    selectedFile = raw; review = r; el('review').hidden = false; el('apply').hidden = r.different;
    el('conflicts').replaceChildren(); el('match').hidden = true; el('mapping').hidden = true;
    el('edition').textContent = '本机：' + r.title + ' · ' + r.edition.slice(0,12);
    if (r.different) {
      el('counts').textContent = '文件版本不同：' + r.original + ' · ' + r.original_edition.slice(0,12) + '。请选择文件对应的本机版本。';
      if (r.from_position) {
        el('mapping').hidden = false; el('from-position').textContent = '文件位置：' + r.from_position + '。书签和笔记保留在原版本。';
        el('map').hidden = !r.target; el('target').textContent = r.target ? '本机接读位置：' + r.target : '';
      }
      const target = works.findIndex(w => w.key === r.original_work.key && w.source === r.original_work.source && w.kind === r.original_work.kind);
      if (target >= 0 && String(target) !== el('work').value) {
        el('match').hidden = false;
        el('match').onclick = () => run(async () => { el('work').value=target; await preview(); });
      }
    } else {
      el('counts').textContent = '可导入 ' + r.receive + ' 条，待选择 ' + r.conflicts.length + ' 条，相同或更早 ' + r.unchanged + ' 条';
      for (const c of r.conflicts) {
        const f = document.createElement('fieldset'), legend = document.createElement('legend');
        legend.textContent = c.key === 'position' ? '续读位置' : c.key.startsWith('note/') ? '笔记修改冲突' : '记录修改冲突'; f.append(legend);
        for (const text of ['本机：'+c.local,c.device+' 的备份：'+c.incoming]) {
          const p = document.createElement('p'); p.textContent=text; f.append(p);
        }
        const lab = document.createElement('label'); lab.textContent='处理方式';
        const sel = document.createElement('select'); sel.dataset.key=c.key;
        sel.append(new Option('稍后决定',''),new Option('采用备份记录','file'),new Option('保留本机记录','local'));
        lab.append(sel); f.append(lab); el('conflicts').append(f);
      }
    }
    el('review').scrollIntoView({block:'start'}); el('status').textContent = '已预览，尚未导入';
  }
  const targetChoice = () => ({chapter_number:Number(el('number').value),chapter_start:el('point').value === 'start'});
  el('number').oninput = el('point').onchange = () => { el('map').hidden = true; el('target').textContent = ''; };
  el('check-map').onclick = () => run(() => preview(targetChoice()));
  el('map').onclick = () => run(async () => {
    await call(api+'/apply',{work:work(),archive:selectedFile,revision:review.revision,confirm_mapping:true,...targetChoice()});
    reset(); el('status').textContent = '已确认本机版本的续读位置';
  });
  el('preview').onclick = () => run(preview);
  el('apply').onclick = () => run(async () => {
    if (!review || review.different) throw Error('请先核对相同版本的备份');
    const choices = {};
    el('conflicts').querySelectorAll('select').forEach(s => { if(s.value) choices[s.dataset.key]=s.value; });
    const r = await call(api+'/apply',{work:work(),archive:selectedFile,revision:review.revision,choices});
    reset(); el('status').textContent = '已确认，导入 ' + r.applied + ' 条变更';
  });
  run(refresh);
})();
