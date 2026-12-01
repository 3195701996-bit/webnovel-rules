(() => {
  const list = params.get('read_list'), entry = params.get('list_entry'), chapter = params.get('chapter_id');
  const target = {source:SOURCE, comic_id:CID, chapter_id:chapter};
  const endpoint = '/api/read-lists/' + encodeURIComponent(list);
  const stage = document.getElementById('stage'), retry = document.getElementById('list-retry');
  const status = document.getElementById('list-status');
  let submitting = false, recorded = false, frame = 0;
  async function confirmPage() {
    frame = 0;
    if (recorded || submitting || !retry.hidden || document.hidden || String(_curChId) !== chapter) return;
    const visible = [...stage.querySelectorAll('.img-wrap img, img.page-img')].some(img => {
      const r = img.getBoundingClientRect();
      return img.complete && img.naturalWidth > 0 && getComputedStyle(img).visibility === 'visible' &&
        r.width > 0 && r.height > 0 && r.top < innerHeight && r.left < innerWidth && r.bottom > 0 && r.right > 0;
    });
    if (!visible) return;
    submitting = true;
    try {
      await requestJSON(endpoint+'/position', {method:'POST',body:{entry_id:entry,target}});
      recorded = true; observer.disconnect(); status.textContent = '';
      for (const [host, name] of events) host.removeEventListener(name, schedule, true);
    } catch (error) {
      status.textContent = '清单位置未保存。' + error.message; retry.hidden = false;
    } finally { submitting = false; }
  }
  function schedule() { if (!frame && !recorded) frame = requestAnimationFrame(confirmPage); }
  const events = [[stage,'load'],[window,'scroll'],[window,'resize'],[document,'visibilitychange']];
  for (const [host,name] of events) host.addEventListener(name,schedule,{capture:true,passive:true});
  const observer = new MutationObserver(schedule);
  observer.observe(stage,{childList:true,subtree:true});
  retry.onclick = () => { retry.hidden = true; schedule(); };
  schedule();
  const next = document.getElementById('list-next');
  next.onclick = async () => {
    next.disabled = true;
    try {
      const {list:current} = await requestJSON(endpoint);
      const idx = current.entries.findIndex(r => r.id === entry);
      const currentTarget = current.entries[idx]?.book?.target;
      if (!currentTarget || Object.keys(target).some(k => target[k] !== currentTarget[k])) throw Error('当前项已改变，请返回清单核对。');
      const row = current.entries[idx+1];
      if (!row) { status.textContent = '已到清单末尾。'; return; }
      if (!row.book) { status.textContent = '下一项' + (row.status === 'missing' ? '缺册' : '待选版本') + '，请返回清单核对。'; return; }
      const t = row.book.target;
      location.assign('/manga_reader?' + new URLSearchParams({source:t.source,cid:t.comic_id,chapter_id:t.chapter_id,
        catalog:'local',read_list:list,list_entry:row.id}));
    } catch (error) { status.textContent = error.message; }
    finally { next.disabled = false; }
  };
})();
