(() => {
  const $ = id => document.getElementById(id);
  const names = {author:'作者', series:'系列', description:'简介'};
  const selected = new Set();
  let books = [], index = 0, review = null, draft = null;
  const status = message => document.querySelector('[role=status]').textContent = message;
  function elem(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  async function api(data, batch) {
    const response = await fetch('/api/bulk-metadata' + (batch ? '?batch=' + encodeURIComponent(batch) : ''),
      data ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)} : {});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || '书库暂不可用');
    return result;
  }
  async function run(task) {
    if ($('controls').disabled) return;
    $('controls').disabled = true;
    try { await task(); }
    catch (error) { status(error.message); }
    finally { $('controls').disabled = false; }
  }
  function invalidate() { review = draft = null; $('review').hidden = true; }
  function identity(row) {
    return (row.kind === 'novel' ? '小说' : '漫画') + ' · ' + [row.label, row.source, row.key].filter(Boolean).join(' / ');
  }
  function choices() {
    const query = $('search').value.trim().toLowerCase();
    const matches = books.filter(row => [row.title,row.author,row.series,identity(row)].join(' ').toLowerCase().includes(query));
    const pages = Math.max(1, Math.ceil(matches.length / 30));
    index = Math.min(index, pages-1);
    $('editions').replaceChildren(...matches.slice(index*30, index*30+30).map(row => {
      const label = elem('label'), box = elem('input'), title = elem('span', row.title);
      label.className = 'edition'; box.type = 'checkbox'; box.value = row.id; box.checked = selected.has(row.id);
      box.disabled = !box.checked && selected.size >= 100;
      title.append(elem('small', identity(row) + (row.author ? ' · '+row.author : '') + (row.series ? ' · '+row.series : '')));
      box.onchange = () => { if (box.checked) selected.add(row.id); else selected.delete(row.id); invalidate(); choices(); };
      label.append(box, title); return label;
    }));
    $('count').textContent = '已选 ' + selected.size + ' / 100 个版本 · '+(index+1)+' / '+pages+' 页';
    $('prev').disabled = !index; $('next').disabled = index+1 >= pages;
  }
  for (const [key, name] of Object.entries(names)) {
    const wrapper = elem('div'), label = elem('label'), check = elem('input');
    const input = elem(key === 'description' ? 'textarea' : 'input');
    wrapper.className = 'edit'; check.type='checkbox'; check.id='use-'+key;
    input.id=key; if (input.tagName === 'INPUT') input.type='text';
    input.setAttribute('aria-label', '新的'+name); input.disabled=true; input.maxLength=key==='description'?8000:300;
    check.onchange=()=>{input.disabled=!check.checked; invalidate();}; input.oninput=invalidate;
    label.append(check, ' '+name); wrapper.append(label,input); $('edits').append(wrapper);
  }
  function show(result) {
    review=result;
    const preview=result.status==='preview';
    $('review').hidden=false; $('heading').textContent=preview?'逐书预览':'批次详情';
    let changes=0, editions=0;
    $('rows').replaceChildren(...result.rows.map(row=>{
      const article=elem('article'), heading=elem('h3',row.title);
      article.append(heading,elem('small',identity(row)));
      let affected=false;
      for (const [key,f] of Object.entries(row.fields)) {
        const line=elem('p');
        if (!f.reason && (preview || f.applied)) { changes++; affected=true; }
        if (!preview && f.applied) {
          const label=elem('label'), box=elem('input'); box.type='checkbox'; box.value=key; box.dataset.work=row.id;
          label.append(box,' 撤销'+names[key]); line.append(label,'　');
        }
        line.append(names[key]+'　'+(f.old || '（空）')+' → '+f.new);
        if (f.reason || f.result) line.append(elem('small',f.reason ? '跳过 · '+f.reason : f.result));
        if ('later' in f) line.append(elem('small','当前值：'+(f.later || '（空）')+'，撤销时保留'));
        article.append(line);
      }
      if (affected) editions++;
      if (row.note) article.append(elem('small',row.note));
      return article;
    }));
    $('scope').textContent='选中 '+result.rows.length+' 个版本，'+(preview?'将修改 ':'待处理 ')+editions+' 个版本的 '+changes+' 个字段';
    $('apply').hidden=!preview; $('apply').disabled=!changes;
    $('resume').hidden=result.status!=='pending'; $('undo').hidden=preview || !changes;
    $('review').scrollIntoView({block:'start'});
  }
  async function refresh() {
    const listing=await api();
    books=listing.items; choices();
    $('history').replaceChildren(...listing.batches.map(b=>new Option(new Date(b.time*1000).toLocaleString()+' · '+b.id.slice(0,8),b.id)));
    $('open').disabled=!listing.batches.length;
  }
  $('search').oninput=()=>{index=0;choices();}; $('prev').onclick=()=>{index--; choices();}; $('next').onclick=()=>{index++; choices();};
  $('preview').onclick=()=>run(async()=>{
    const edits={}; for (const k of Object.keys(names)) if ($('use-'+k).checked) edits[k]=$(k).value;
    draft={selection:[...selected],edits}; show(await api({action:'preview',...draft})); status('请核对各版本的改动');
  });
  async function commit(action, extra={}) {
    const batch = review.batch;
    let result;
    try {
      result = await api({action,batch,revision:review.revision,...extra});
    } catch (error) {
      // A lost response may follow a committed edition. Reopen the durable receipt.
      await refresh();
      if (Array.from($('history').options).some(option => option.value === batch)) {
        $('history').value = batch;
        show(await api(null,batch));
      }
      throw error;
    }
    show(result); await refresh(); $('history').value=result.batch; status(action==='undo'?'已核对所选字段':'批次已执行');
  }
  $('apply').onclick=()=>run(()=>commit('apply',draft));
  $('resume').onclick=()=>run(()=>commit('resume'));
  $('undo').onclick=()=>run(async()=>{
    const targets={};
    for (const box of $('rows').querySelectorAll('input:checked')) (targets[box.dataset.work] ||= []).push(box.value);
    if (!Object.keys(targets).length) throw Error('请先勾选要撤销的字段');
    await commit('undo',{targets});
  });
  $('open').onclick=()=>run(async()=>{show(await api(null,$('history').value));status('已读取批次');});
  run(refresh);
})();
