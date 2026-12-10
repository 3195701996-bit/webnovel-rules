function bindPanelEdits() {
  const trigger = document.querySelector('#panel-edit-open');
  if (!trigger || SOURCE !== 'local_cbz') return;
  trigger.hidden = false;
  const dialog = document.querySelector('#panel-edits');
  const field = dialog.querySelector('fieldset'), select = field.querySelector('select');
  const status = dialog.querySelector('[role=status]'), region = field.querySelector('.region');
  const action = name => field.querySelector('[data-action="' + name + '"]');
  let result, index, frames, dirty, generation, controller, endpoint, downloadURL;
  const cut = field.querySelector('input[type=range]');
  cut.oninput = () => { field.querySelector('output').textContent = cut.value + '%'; };
  function splitAt(start, end) {
    return Math.max(start+1, Math.min(end-1, start+Math.round((end-start)*cut.valueAsNumber/100)));
  }
  function render() {
    select.replaceChildren(...frames.map((_, i) => new Option('第 ' + (i + 1) + ' 格', i)));
    select.selectedIndex = index;
    const [l,t,r,b] = frames[index];
    Object.assign(region.style, {left:100*l/result.width+'%',top:100*t/result.height+'%',
      width:100*(r-l)/result.width+'%',height:100*(b-t)/result.height+'%'});
    action('earlier').disabled = index === 0;
    action('later').disabled = index + 1 === frames.length;
    action('horizontal').disabled = b-t < 2 || frames.length >= 64;
    action('vertical').disabled = r-l < 2 || frames.length >= 64;
    action('save').disabled = !dirty && result.saved;
    action('export').disabled = dirty || !result.has_edits;
  }
  select.onchange = () => { index = select.selectedIndex; render(); };
  for (const name of ['horizontal','vertical','earlier','later']) {
    action(name).onclick = () => {
      const [l,t,r,b] = frames[index];
      if (name === 'horizontal') {
        const y = splitAt(t,b);
        frames.splice(index,1,[l,t,r,y],[l,y,r,b]);
      } else if (name === 'vertical') {
        const x = splitAt(l,r);
        const halves = [[l,t,x,b],[x,t,r,b]];
        frames.splice(index,1,...(window._curImgs.rtl ? halves.reverse() : halves));
      } else {
        const next = index + (name === 'earlier' ? -1 : 1);
        [frames[index],frames[next]] = [frames[next],frames[index]];
        index = next;
      }
      dirty = true; status.textContent = '本页有未保存的校订'; render();
    };
  }
  function active(signal) { return !signal.aborted && dialog.open && generation === _curGen; }
  action('save').onclick = async () => {
    const signal = controller.signal;
    field.disabled = true;
    try {
      const saved = await requestJSON(endpoint, {method:'PUT',signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({revision:result.revision, frames})});
      if (!active(signal)) return;
      result = saved; dirty = false; render(); status.textContent = '本页校订已保存';
    } catch (e) { if (active(signal)) status.textContent = e.message; }
    finally { if (active(signal)) field.disabled = false; }
  };
  let downloadFrame;
  action('export').onclick = () => {
    downloadFrame?.remove();
    downloadFrame = createCbzDownloadFrame(downloadURL, reason => {
      status.textContent = '导出失败：' + reason;
      downloadFrame?.remove();
    });
    dialog.append(downloadFrame);
    status.textContent = '正在准备全书副本，开始保存后可在浏览器下载列表查看';
  };
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    controller?.abort();
    downloadFrame?.remove();
  });
  trigger.onclick = async () => {
    if (loading || !_curChId) return;
    controller?.abort(); controller = new AbortController();
    const signal = controller.signal;
    const slot = settings.mode === 'scroll' ? currentPage()-1 : _pageIdx;
    const original = window._curImgs.pageNumbers?.[slot] ?? slot+1;
    const base = chapterManifestUrl(_curChId).split('/urls?')[0];
    endpoint = base+'/panel-edit/'+original+'?direction='+(window._curImgs.rtl?'rtl':'ltr');
    downloadURL = base.split('/chapter/')[0]+'/panel-edits.cbz';
    field.querySelector('img').src = base+'/img/'+(original-1)+'?catalog=local';
    toggleSettings(false); generation = _curGen; field.hidden = true;
    status.textContent = '正在读取原页分镜…'; dialog.showModal();
    try {
      const data = await requestJSON(endpoint,{signal});
      if (!active(signal)) return;
      result=data; frames=data.frames; index=0; dirty=false; cut.value=50; cut.oninput(); render();
      field.hidden=false; field.disabled=false;
      status.textContent = data.saved ? '已载入本页校订' : '可从识别结果拆分或调整阅读顺序';
    } catch (e) { if (active(signal)) status.textContent = e.message; }
  };
}
