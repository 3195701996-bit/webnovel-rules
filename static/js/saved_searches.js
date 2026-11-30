(() => {
  'use strict';
  const endpoint = '/api/saved-searches';
  async function save({name, source_name, ...query}) {
    try {
      await requestJSON(endpoint, {method: 'POST', body: {query, name, source_name}});
      toast('已保存，可从书架重新打开', 'ok');
    } catch (error) { toast(error.message, 'error'); }
  }
  window.SavedSearches = {save};
  const list = document.getElementById('saved-list');
  if (!list) return;
  const status = document.getElementById('saved-status');
  const retry = document.getElementById('saved-retry');
  async function load() {
    retry.hidden = true;
    try {
      const {items} = await requestJSON(endpoint);
      const rows = items.map(item => {
        const row = document.createElement('article');
        row.className = 'card actions';
        const link = document.createElement('a');
        link.className = 'btn'; link.href = item.href; link.textContent = item.name;
        const info = document.createElement('span');
        info.textContent = item.description;
        const remove = document.createElement('button');
        remove.className = 'btn'; remove.textContent = '移除';
        remove.setAttribute('aria-label', '移除 ' + item.name);
        remove.onclick = async () => {
          remove.disabled = true;
          try {
            await requestJSON(endpoint + '/' + encodeURIComponent(item.id), {method: 'DELETE'});
            row.remove();
            if (!list.children.length) status.textContent = '还没有保存的搜索。可在搜索或分类页保存条件。';
          } catch (error) { remove.disabled = false; toast(error.message, 'error'); }
        };
        row.append(link, info, remove); return row;
      });
      list.replaceChildren(...rows);
      status.textContent = rows.length ? '' : '还没有保存的搜索。可在搜索或分类页保存条件。';
    } catch (error) { status.textContent = error.message; retry.hidden = false; }
  }
  retry.onclick = load;
  load();
})();
