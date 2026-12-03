// Images do not expose HTTP error details. Probe only a failed local page on this reader.
async function showLocalPageRepair(placeholder, image, url, slot, chapter, generation) {
  const endpoint = '/api/manga/jm/' + encodeURIComponent(CID) + '/chapter/' + encodeURIComponent(chapter);
  if (!url.startsWith(endpoint + '/img/')) return false;
  const active = () => generation === _curGen && image.isConnected && placeholder.isConnected;
  let response;
  try {
    const local = new URL(url, location.origin);
    local.searchParams.set('catalog', 'local');
    response = await fetch(local, {method:'HEAD', cache:'no-store', redirect:'error'});
  } catch {
    return !active();
  }
  if (!active()) return true;
  const code = response.headers.get('X-Reader-Image-Error');
  let reason;
  if (response.status === 422 && code === 'unreadable-local-page') reason = '本地图片损坏';
  else if (response.status === 409 && code === 'stale-image-cache') reason = '本地图片来自旧版';
  else return false;

  const message = document.createElement('span');
  message.textContent = '第 ' + slot + ' 页' + reason + '。';
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'btn small retry-btn';
  button.textContent = '重新获取本章';
  placeholder.replaceChildren(message, button);
  button.onclick = async event => {
    event.stopPropagation();
    if (!active() || button.disabled || !window.confirm('联网重新获取本章？全部图片校验通过后替换本地文件。')) return;
    button.disabled = true;
    message.textContent = '正在获取本章…';
    const path = endpoint + '/refetch';
    try {
      const started = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({confirmed:true})});
      let job = await started.json();
      if (!started.ok || !job.job) throw new Error(job.error || '未能开始获取本章');
      const statusUrl = path + '?job=' + encodeURIComponent(job.job);
      while (job.state === 'running' && active()) {
        await new Promise(resolve => setTimeout(resolve, 750));
        if (!active()) return;
        const status = await fetch(statusUrl, {cache:'no-store'});
        job = await status.json();
        if (!status.ok) throw new Error(job.error || '无法读取获取进度');
      }
      if (!active()) return;
      if (job.state !== 'ready') throw new Error(job.error || '获取未完成，已保留原章节');
      const position = settings.mode === 'scroll' ? currentPage() - 1 : _pageIdx;
      pg0 = window._curImgs?.pageNumbers?.[position] ?? position + 1;
      await gotoChapter(chIdx, true);
    } catch (error) {
      if (active()) {
        message.textContent = error.message + '。';
        button.disabled = false;
      }
    }
  };
  return true;
}
