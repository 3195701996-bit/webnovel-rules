// The individual picker and directory review send the same original file bytes.
const localMediaImport = (() => {
  async function post(url, body, headers) {
    const response = await fetch(url, {method:'POST', body, headers});
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !(data.ok === true || (url === '/api/audiobooks/preview' && typeof data.token === 'string'))) throw Error(data.error || '无法导入文件（HTTP ' + response.status + '）');
    return data;
  }
  function book(file) {
    const route = /\.cb[rz]$/i.test(file.name) ? '/api/manga/import' : '/api/books/import';
    return post(route + '?filename=' + encodeURIComponent(file.name), file, {'Content-Type':'application/octet-stream'});
  }
  async function audio(file) {
    if (!file.size || file.size > 2 * 1024 ** 3) throw Error('音频须为非空文件，最大 2 GiB');
    const form = new FormData();
    form.append('file', file);
    const preview = await post('/api/audiobooks/preview', form);
    try {
      return await post('/api/audiobooks/import', JSON.stringify({token:preview.token}), {'Content-Type':'application/json'});
    } catch (error) {
      await fetch('/api/audiobooks/preview/' + encodeURIComponent(preview.token), {method:'DELETE'}).catch(() => {});
      throw error;
    }
  }
  return {book, audio};
})();
