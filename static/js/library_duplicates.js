(() => {
  const action = document.querySelector('#scan');
  const status = document.querySelector('#status');
  const results = document.querySelector('#results');
  const container = document.querySelector('#groups');
  const groups = new Map();
  let stream;

  function scope() {
    return document.querySelector('input[name=kind]:checked').value;
  }

  function clearResults() {
    groups.clear();
    container.replaceChildren();
    results.hidden = true;
  }

  function stop() {
    if (stream) stream.close();
    stream = null;
  }

  function cancel() {
    stop();
    clearResults();
    status.textContent = '已取消扫描。';
    action.textContent = '重新扫描';
  }

  function fail(reason) {
    stop();
    clearResults();
    status.dataset.error = '';
    status.textContent = reason || '扫描中断，请重试。';
    action.textContent = '重试扫描';
  }

  function sourceLabel(row) {
    if (row.source === 'local_cbz') return '本地 CBZ';
    if (row.source_name || row.source) return row.source_name || row.source;
    if (row.file_role === 'compiled') {
      // Downloaded book keys from book_key_of end in a ten-digit URL hash.
      const knownSource = /^(.+)_[0-9a-f]{10}$/.exec(row.key);
      return knownSource ? '书源 · ' + knownSource[1] : '书库 · ' + row.key;
    }
    return row.kind === 'novel' ? '本地小说' : '本地漫画';
  }

  function workLink(row) {
    const link = document.createElement('a');
    link.className = 'work';
    link.textContent = row.title || row.key || row.comic;
    if (row.kind === 'novel') {
      link.href = '/novel_detail?' + new URLSearchParams({key: row.key, name: link.textContent});
    } else {
      link.href = '/manga_detail?' + new URLSearchParams({
        source: row.source, id: row.comic, title: link.textContent, catalog: 'local',
      });
    }
    return link;
  }

  function pagePreview(box, number) {
    const figure = document.createElement('figure');
    const image = document.createElement('img');
    const caption = document.createElement('figcaption');
    image.alt = '相同内页预览';
    const back = document.createElement('button');
    caption.id = 'preview-caption-' + number;
    back.setAttribute('aria-describedby', caption.id);
    back.type = 'button';
    back.className = 'btn more';
    back.textContent = '返回所选页码';
    back.hidden = true;
    back.onclick = () => selected.focus();
    figure.append(image, caption, back);
    box.append(figure);
    let selected;
    return (row, button, bringIntoView) => {
      if (selected) selected.setAttribute('aria-pressed', 'false');
      selected = button;
      selected.setAttribute('aria-pressed', 'true');
      const origin = '《' + row.title + '》' + (row.name || row.chapter) + ' · 第 ' + row.page + ' 页';
      image.hidden = false;
      image.onerror = () => {
        image.hidden = true;
        caption.textContent = origin + ' 暂时无法预览。文件可能已变化或移走，请重新扫描。';
      };
      caption.textContent = '预览取自' + origin;
      image.src = row.image;
      if (bringIntoView) {
        back.hidden = false;
        back.focus({preventScroll: true});
        figure.scrollIntoView({block: 'nearest'});
      }
    };
  }

  function groupBy(rows, keyFor) {
    const buckets = new Map();
    for (const row of rows) {
      const key = keyFor(row);
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(row);
    }
    return buckets;
  }

  function chapterPages(parent, rows, name, select, first) {
    const title = document.createElement('h4');
    title.textContent = name;
    const choices = document.createElement('div');
    choices.className = 'page-choices';
    choices.setAttribute('role', 'group');
    choices.setAttribute('aria-label', name + ' · 选择预览页');
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'btn more';
    let shown = 0;
    function appendBatch() {
      const start = shown;
      for (const row of rows.slice(start, start + 20)) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn';
        button.textContent = '第 ' + row.page + ' 页';
        button.setAttribute('aria-pressed', 'false');
        button.onclick = () => select(row, button, true);
        choices.append(button);
        if (row === first) select(row, button);
        shown++;
      }
      more.hidden = shown === rows.length;
      more.textContent = '显示更多页码（' + shown + ' / ' + rows.length + '）';
      if (start) choices.children[start].focus();
    }
    parent.append(title, choices, more);
    more.onclick = appendBatch;
    appendBatch();
  }

  function makeGroup(rows, number, pages) {
    const works = groupBy(rows, row => JSON.stringify([row.kind, row.source, row.key || row.comic]));
    const editions = Array.from(works.values(), locations => locations[0]);
    const label = row => JSON.stringify([sourceLabel(row), row.title]);
    const sameTitle = groupBy(editions, label);
    const box = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = '第 ' + number + ' 组 · ' + (rows[0].title || '未命名作品') +
      ' 等 ' + works.size + ' 部作品（' + rows.length + ' 处）';
    box.append(summary);
    box.addEventListener('toggle', function openGroup() {
      if (!box.open) return;
      box.removeEventListener('toggle', openGroup);
      const select = pages && pagePreview(box, number);
      for (const locations of works.values()) {
        const row = locations[0];
        const work = document.createElement('article');
        const title = document.createElement('h3');
        title.append(workLink(row));
        const source = document.createElement('p');
        source.className = 'meta';
        source.textContent = sourceLabel(row);
        if (sameTitle.get(label(row)).length > 1) source.textContent += ' · 作品 ID ' + (row.key || row.comic);
        work.append(title, source);
        box.append(work);
        if (pages) {
          const chapters = groupBy(locations, loc => loc.chapter);
          const names = groupBy(Array.from(chapters.values(), items => items[0]), loc => loc.name);
          for (const [id, items] of chapters) {
            const name = items[0].name;
            const heading = name && name !== id && names.get(name).length > 1 ? name + '（' + id + '）' : name || id;
            chapterPages(work, items, heading, select, rows[0]);
          }
        } else {
          for (const loc of locations) {
            const file = document.createElement('p');
            file.textContent = (loc.file_role === 'compiled' ? '已生成 TXT' : '导入原件') + ' · ' + loc.filename;
            work.append(file);
          }
        }
      }
    });
    return box;
  }

  function finish(row, pages) {
    stop();
    const label = pages ? '漫画内页' : '整书文件';
    const summary = '共 ' + row.files + ' 项，已比对 ' + row.hashed + ' 项。';
    status.textContent = summary + (row.skipped ? '跳过 ' + row.skipped + ' 项。' : '') +
      (groups.size ? '发现 ' + groups.size + ' 组相同内容。' : '在已检查的' + label + '中未发现跨作品重复。');
    action.textContent = '重新扫描';
    if (!groups.size) return;
    document.querySelector('#result-title').textContent = label + ' · 匹配结果';
    const fragment = document.createDocumentFragment();
    let index = 0;
    for (const rows of groups.values()) {
      const box = makeGroup(rows, ++index, pages);
      box.open = index === 1;
      fragment.append(box);
    }
    container.append(fragment);
    results.hidden = false;
  }

  function start() {
    clearResults();
    delete status.dataset.error;
    const kind = scope();
    action.textContent = '取消扫描';
    status.textContent = '正在清点本地文件…';
    const active = new EventSource('/api/library/duplicates?' + new URLSearchParams({kind}));
    stream = active;
    active.onerror = () => {
      if (stream === active) fail('扫描连接中断，请重试。');
    };
    active.onmessage = ({data}) => {
      if (stream !== active) return;
      try {
        const row = JSON.parse(data);
        switch (row.event) {
          case 'inventory':
            status.textContent = '正在清点，已找到 ' + row.files + ' 项…';
            break;
          case 'compare':
            status.textContent = '正在比对 ' + row.checked + ' / ' + row.total + ' 项…';
            break;
          case 'match':
            if (!groups.has(row.digest)) groups.set(row.digest, []);
            groups.get(row.digest).push(...row.locations);
            break;
          case 'done':
            finish(row, kind === 'pages');
            break;
          case 'error':
            fail(row.error);
            break;
        }
      } catch {
        fail('无法读取扫描结果，请重试。');
      }
    };
  }

  action.onclick = () => stream ? cancel() : start();
  document.querySelector('fieldset').onchange = () => {
    stop();
    clearResults();
    delete status.dataset.error;
    status.textContent = '';
    action.textContent = '开始扫描';
  };
  window.addEventListener('pagehide', () => { if (stream) cancel(); });
})();
