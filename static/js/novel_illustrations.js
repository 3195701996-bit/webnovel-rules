function mountIllustrationRepair(key, chapters, request) {
  const dialog = document.querySelector('#illustration-repair');
  const field = dialog.querySelector('input');
  const result = dialog.querySelector('[role=status]');
  const submit = dialog.querySelector('[data-repair]');
  const close = dialog.querySelector('[data-close]');
  let busy = false;
  function selected() {
    return chapters().find(ch => ch.index === field.valueAsNumber && ch.downloaded);
  }
  field.oninput = () => {
    const chapter = selected();
    result.textContent = chapter ? chapter.name : '请选择已下载的目录章号';
    submit.disabled = !chapter;
  };
  document.querySelector('#illustration-repair-open').onclick = () => {
    field.value = chapters().find(ch => ch.downloaded)?.index || '';
    field.oninput(); dialog.showModal();
  };
  close.onclick = () => dialog.close();
  dialog.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
  submit.onclick = async () => {
    const chapter = selected();
    if (busy || !chapter) return;
    busy = true; close.disabled = submit.disabled = field.disabled = true;
    result.textContent = '正在核对本章插图…';
    try {
      const url = '/api/books/' + encodeURIComponent(key) + '/chapter/' + chapter.index + '/illustrations';
      const data = await request(url, {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({chapter_url:chapter.url}), timeout:65000});
      result.textContent = '本章已保存 ' + data.saved + ' 处插图，待补 ' + data.missing + ' 处。';
    } catch (error) { result.textContent = error.message; }
    finally { busy = false; close.disabled = submit.disabled = field.disabled = false; }
  };
}
