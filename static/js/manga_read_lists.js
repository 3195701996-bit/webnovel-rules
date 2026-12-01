(() => {
  const el = id => document.getElementById(id), api = '/api/read-lists';
  const id = new URLSearchParams(location.search).get('id');
  const path = api + '/' + encodeURIComponent(id);
  const detailUrl = key => '/read-lists?' + new URLSearchParams({id:key});
  const notice = msg => { el('notice').textContent = msg; };
  function link(name, href) {
    const a = document.createElement('a'); a.textContent = name; a.href = href; return a;
  }
  function button(name, click) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'btn'; b.textContent = name; b.onclick = click;
    return b;
  }
  if (!id) {
    requestJSON(api).then(data => {
      for (const list of data.lists) {
        const li = document.createElement('li'); li.append(link(list.name, detailUrl(list.id))); el('lists').append(li);
      }
      if (!data.lists.length) notice('还没有阅读清单。');
    }).catch(e => notice(e.message));
    async function create(form, upload) {
      const submit = form.querySelector('button'); submit.disabled = true;
      try {
        let result;
        if (upload) {
          const file = form.elements.file.files[0];
          if (file.size > 2097152) throw Error('CBL 超过 2 MiB');
          const res = await fetch(api+'/import', {method:'POST', body:file, headers:{'Content-Type':'application/xml'}});
          result = await res.json();
          if (!res.ok || !result.ok) throw Error(result.error || 'CBL 导入失败');
        } else {
          result = await requestJSON(api, {method:'POST', body:{name:form.elements.name.value}});
        }
        location.assign(detailUrl(result.list.id) + (upload ? (result.created ? '' : '&existing=1') : '&edit=1'));
      } catch (error) { notice(error.message); submit.disabled = false; }
    }
    for (const mode of ['import','create']) el(mode).onsubmit = e => {
      e.preventDefault(); create(e.currentTarget, mode === 'import');
    };
    return;
  }
  let doc, rows, editing = false, busy = false, dirty = false;
  let selecting, query = '', offset = 0, searchTicket = 0;
  const specName = s => [s.series || '未提供系列名', s.number && '#' + s.number,
    s.volume && '卷 ' + s.volume, s.year].filter(Boolean).join(' · ');
  const version = b => [b.edition, b.title, b.chapter, b.filename,
    b.target.source === 'local_cbz' ? '本机 CBZ' : b.target.source].filter(Boolean).join(' · ');
  function versionId(target) {
    return [target.source,target.comic_id,target.chapter_id].join(' / ');
  }
  const reader = row => '/manga_reader?' + new URLSearchParams({source:row.book.target.source,
    cid:row.book.target.comic_id, chapter_id:row.book.target.chapter_id, catalog:'local', read_list:id, list_entry:row.id});
  function render(focus) {
    el('entries').replaceChildren();
    el('tools').hidden = !editing; el('edit').hidden = editing;
    const marked = rows.find(row => row.id === doc.position);
    el('resume').hidden = editing || !marked?.book;
    if (!el('resume').hidden) el('resume').href = reader(marked);
    el('summary').textContent = rows.length + ' 项 · 缺册 ' + rows.filter(r => r.status === 'missing').length +
      ' · 待选版本 ' + rows.filter(r => r.status === 'ambiguous').length;
    rows.forEach((row,index) => {
      const li = document.createElement('li');
      const title = specName(row.spec);
      li.append(!editing && row.book ? link(title, reader(row)) : document.createTextNode(title));
      const note = document.createElement('small');
      note.textContent = (row.id === doc.position ? '上次读到 · ' : '') +
        (row.book ? version(row.book) : row.status === 'ambiguous' ? (row.match_count === 1 ? '卷次待核对' : '同名歧义') + ' · ' + row.match_count + ' 个候选版本' :
          '缺册 · 本机没有可确认的卷册');
      if (row.target) note.title = versionId(row.target);
      li.append(note);
      if (editing) {
        const actions = document.createElement('div'); actions.className = 'actions';
        for (const [label,delta] of [['上移',-1],['下移',1]]) {
          const move = button(label, () => {
            rows.splice(index,1); rows.splice(index+delta,0,row); dirty = true;
            render([index+delta, index+2*delta >= 0 && index+2*delta < rows.length ? label : delta === -1 ? '下移' : '上移']);
          });
          move.disabled = index+delta < 0 || index+delta >= rows.length; actions.append(move);
        }
        actions.append(button('选择版本', () => pick(index)), button('移出清单', () => {
          rows.splice(index,1); dirty = true; render([Math.min(index,rows.length-1),'选择版本']);
        }));
        li.append(actions);
      }
      el('entries').append(li);
    });
    if (focus) {
      const row = el('entries').children[focus[0]];
      (Array.from(row?.querySelectorAll('button') || []).find(b => b.textContent === focus[1]) || el('add')).focus();
    }
  }
  function display(data, active) {
    doc = data; rows = data.entries; editing = active; dirty = false;
    el('name').value = data.name; el('heading').textContent = document.title = data.name;
    el('detail').hidden = false; render();
  }
  async function reload(active) {
    const data = await requestJSON(path); display(data.list,active);
  }
  const params = new URLSearchParams(location.search);
  reload(params.has('edit')).then(() => {
    if (params.has('existing')) notice('这份清单已导入，已打开原清单。');
  }).catch(e => notice(e.message));
  el('edit').onclick = () => { editing = true; render(); el('name').focus(); };
  el('name').oninput = () => { dirty = true; };
  el('cancel').onclick = () => reload(false).then(() => { notice('已重新读取。'); el('edit').focus(); }).catch(e => notice(e.message));
  el('save').onclick = async () => {
    if (busy) return;
    busy = true; el('tools').inert = el('entries').inert = true;
    try {
      const entries = rows.map(r => r.id ? (r.changed ? {id:r.id,target:r.target} : {id:r.id}) : {target:r.target});
      const data = await requestJSON(path,{method:'PUT',body:{revision:doc.revision,name:el('name').value,entries}});
      display(data.list,false); notice('清单已保存。'); el('edit').focus();
    } catch (error) { notice('保存未确认。' + error.message); }
    finally { busy = false; el('tools').inert = el('entries').inert = false; }
  };
  window.addEventListener('beforeunload', e => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });
  function showBooks(books) {
    const list = el('books'); list.replaceChildren();
    for (const b of books) {
      const li = document.createElement('li'); li.append(document.createTextNode(specName(b)));
      const desc = document.createElement('small'); desc.textContent = version(b);
      const ident = document.createElement('details'), summary = document.createElement('summary');
      summary.textContent = '版本标识 · ' + b.target.comic_id.slice(0,12);
      ident.append(summary, document.createTextNode(versionId(b.target)));
      li.append(desc, ident, button('选用此版本', () => {
        const row = selecting < 0 ? {spec:b} : rows[selecting];
        Object.assign(row,{book:b,target:b.target,status:'ready',changed:true});
        if (selecting < 0) rows.push(row);
        dirty = true; el('picker').close(); render([selecting < 0 ? rows.length-1 : selecting,'选择版本']);
      })); list.append(li);
    }
  }
  async function search() {
    const ticket = ++searchTicket;
    el('books').replaceChildren(); el('prev').hidden = el('next').hidden = true;
    el('picker-status').textContent = '正在查找…';
    try {
      const data = await requestJSON(api+'/books?'+new URLSearchParams({q:query,offset}));
      if (ticket !== searchTicket) return;
      showBooks(data.books);
      el('picker-status').textContent = data.total ? '共 ' + data.total + ' 个本机卷册' : '没有匹配的本机卷册。';
      el('prev').hidden = !offset; el('next').hidden = offset + data.books.length >= data.total;
    } catch (e) { if (ticket === searchTicket) el('picker-status').textContent = e.message; }
  }
  function pick(index) {
    selecting = index; offset = 0; query = ''; el('search').elements.q.value = '';
    el('picker').showModal();
    const row = rows[index];
    if (row?.candidates?.length) {
      ++searchTicket; showBooks(row.candidates);
      el('picker-status').textContent = '匹配版本 ' + row.candidates.length + ' 个，也可查找其他本机卷册。';
      el('prev').hidden = el('next').hidden = true;
    } else search();
  }
  el('add').onclick = () => pick(-1);
  el('search').onsubmit = e => { e.preventDefault(); query = e.currentTarget.elements.q.value; offset = 0; search(); };
  el('prev').onclick = () => { offset = Math.max(0,offset-50); search(); };
  el('next').onclick = () => { offset += 50; search(); };
  el('close').onclick = () => el('picker').close();
})();
