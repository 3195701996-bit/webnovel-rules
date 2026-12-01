(() => {
  'use strict';
  // Serialized into the user's bookmark. This function runs on the article origin.
  function sendPage(reader) {
    const selection = window.getSelection();
    const hasSelection = selection && !selection.isCollapsed;
    const title = document.title;
    const url = location.href;
    let text = hasSelection ? selection.toString().trim() : '';
    if (!hasSelection) {
      const articles = [...document.querySelectorAll('article')].filter(node =>
        !node.parentElement?.closest('article,nav,aside,footer,[hidden],[aria-hidden=true]') && node.getClientRects().length);
      const main = document.querySelector('main, [role="main"]');
      // Read rendered text only; keep navigation, form fields and hidden text out.
      const blocks = [], parts = [];
      function flush(literal = false) {
        const raw = parts.join('');
        parts.length = 0;
        const value = literal ? raw.replace(/^\n+|\n+$/g, '') :
          raw.replace(/[ \t]*\n[ \t]*/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
        if (value) blocks.push(value);
      }
      function read(node, literal = false) {
        if (node.nodeType === Node.TEXT_NODE) {
          parts.push(literal ? node.nodeValue : node.nodeValue.replace(/\s+/g, ' '));
          return;
        }
        if (node.nodeType !== Node.ELEMENT_NODE ||
            node.matches('script,style,template,noscript,nav,aside,footer,form,input,textarea,button,iframe,svg,[contenteditable],[hidden],[aria-hidden=true]')) return;
        if (node.matches('a.headerlink[href^="#"]') && ['¶','#','§','🔗'].includes(node.textContent.trim())) return;
        const style = getComputedStyle(node);
        if (style.display === 'none' || style.visibility === 'hidden') return;
        const pre = node.tagName === 'PRE' && !literal;
        if (pre) flush();
        const keep = literal || pre;
        const block = !keep && node.tagName !== 'BR' && !['inline','inline-block','contents'].includes(style.display);
        if (node.tagName === 'BR') parts.push('\n');
        if (block) parts.push('\n\n');
        for (const child of node.childNodes) read(child, keep);
        if (pre) flush(true);
        if (block) parts.push('\n\n');
      }
      if (articles.length) articles.forEach(article => read(article));
      else if (main) read(main);
      flush();
      text = blocks.join('\n\n');
    }
    const popup = window.open(reader + '/web-capture#receive', '_blank');
    if (!popup) { alert('请允许打开阅读器窗口，或在阅读器的「收藏网页」粘贴网址。'); return; }
    function deliver(event) {
      if (event.source !== popup || event.origin !== reader || event.data !== 'web-capture-ready') return;
      window.removeEventListener('message', deliver);
      clearTimeout(timer);
      popup.postMessage({type:'web-capture-draft', url, title,
        scope:hasSelection ? 'selection' : text ? 'article' : 'link', text}, reader);
    }
    window.addEventListener('message', deliver);
    const timer = setTimeout(() => window.removeEventListener('message', deliver), 120000);
  }

  const byId = id => document.getElementById(id);
  const form = byId('capture-form');
  const fields = form.elements;
  const mode = fields.scope;
  const bookmark = byId('bookmark');
  const code = 'javascript:' + encodeURIComponent('(' + sendPage.toString() + ')(' + JSON.stringify(location.origin) + ')');
  bookmark.href = code;
  const messages = {link:'只保存来源网址，可离线查看链接；网页正文不会入库。',
    selection:'只保存下方选中的文字和来源。', article:'保存本页正文和来源。留空预览时读取此网址，仅处理当前一页。'};
  let preview = null;
  const drafts = {selection:'', article:''};
  let active = 'link';

  function message(value, error = false) {
    byId('message').textContent = value;
    byId('message').toggleAttribute('data-error', error);
  }
  function scopeChanged() {
    if (active !== 'link') drafts[active] = fields.text.value;
    active = mode.value;
    fields.text.value = drafts[active] || '';
    byId('passage').hidden = active === 'link';
    byId('scope-hint').textContent = messages[active];
  }
  mode.addEventListener('change', scopeChanged);
  scopeChanged();
  fields.url.value = new URLSearchParams(location.search).get('url') || '';
  if (location.hash === '#receive' && window.opener) {
    const sender = window.opener;
    function receive(event) {
      const data = event.data;
      if (event.source !== sender || data?.type !== 'web-capture-draft' || !Object.hasOwn(messages, data.scope)) return;
      try { if (new URL(data.url).origin !== event.origin) return; } catch { return; }
      window.removeEventListener('message', receive);
      window.opener = null;
      history.replaceState(null, '', location.pathname);
      fields.url.value = data.url;
      fields.title.value = data.title;
      mode.value = data.scope;
      scopeChanged();
      fields.text.value = data.text;
      form.querySelector('[type=submit]').focus();
    }
    window.addEventListener('message', receive);
    sender.postMessage('web-capture-ready', '*');
  }
  bookmark.addEventListener('click', event => {
    event.preventDefault(); message('请将「存到阅读器」加入书签，再到文章页面使用。');
  });
  byId('copy').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(code);
      message('书签地址已复制。');
    } catch {
      byId('manual-copy').hidden = false;
      const area = byId('manual-copy').querySelector('textarea');
      area.value = code; area.select();
      message('请复制已选中的书签地址。');
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const data = {url:fields.url.value, title:fields.title.value, scope:active};
    if (active === 'selection' || (active === 'article' && fields.text.value)) data.text = fields.text.value;
    byId('draft').disabled = true;
    message('正在准备预览…');
    try {
      preview = await requestJSON('/api/web-captures/preview', {method:'POST', body:data, timeout:25000});
      byId('book-title').textContent = preview.title;
      byId('source').href = preview.url;
      byId('source').textContent = preview.url;
      byId('range').textContent = mode.selectedOptions[0].textContent +
        (active === 'link' ? ' · 未保存正文' : ' · ' + Array.from(preview.text).length + ' 字');
      byId('excerpt').textContent = preview.text;
      byId('versions').textContent = preview.existing ? '此版本已在书库，将复用已有版本。' :
        preview.versions ? '此网址已有其他收藏，将另存为新版本。' : '';
      form.hidden = true; byId('preview').hidden = false; message('');
      byId('preview-title').focus();
    } catch (err) { message(err.message, true); }
    finally { byId('draft').disabled = false; }
  });
  byId('edit').addEventListener('click', () => {
    preview = null; byId('preview').hidden = true; form.hidden = false;
    message(''); mode.focus();
  });
  byId('save').addEventListener('click', async () => {
    const {url,title,scope,text,revision} = preview;
    byId('save').disabled = true; byId('edit').disabled = true;
    try {
      const saved = await requestJSON('/api/web-captures', {method:'POST',body:{url,title,scope,text,revision}});
      byId('read').href = saved.reader_url;
      byId('detail').href = saved.detail_url;
      byId('preview').hidden = true; byId('result').hidden = false;
      message(saved.created ? '已保存到书架和稍后读。' : '已复用书库版本，并加入稍后读。');
      byId('read').focus();
    } catch (err) { message(err.message, true); }
    finally { byId('save').disabled = false; byId('edit').disabled = false; }
  });
})();
