// Edition references shared by the batch picker and the actions on a single result.
function discoveryEditions(kind, group) {
  const novel = kind === 'novel';
  const sources = group.sources?.length ? group.sources : [group];
  const single = sources.length === 1 ? group : null;
  return sources.flatMap(source => {
    const uid = novel ? source.source_uid : source.source;
    const id = novel ? source.book_url : source.id;
    if (!uid || id == null || id === '') return [];
    const title = (novel ? source.name || group.name : source.title || group.title) || String(id);
    const meta = editionQuery({}, source, single);
    const item = {kind, source:uid, title, author:meta.get('author') || '', tags:meta.getAll('tags')};
    if (novel) Object.assign(item, {key:'', url:id});
    else Object.assign(item, {key:String(id), local:false});
    const cover = source.cover || single?.cover;
    if (cover) item.cover = cover;
    return [{item, sourceName:source.source_name || single?.source_name || uid}];
  });
}

function readableEdition({item, sourceName}) {
  function nameOf(value) {
    const text = typeof value === 'string' ? value.trim() : '';
    return text !== item.source && !/^https?:\/\//i.test(text) ? text : '';
  }
  let name = nameOf(sourceName);
  if (!name) {
    const options = document.querySelector('#src, #search-source')?.options || [];
    name = nameOf(Array.from(options).find(option => option.value === item.source)?.label);
  }
  const author = [item.author].flat().filter(a => typeof a === 'string' && a.trim())
    .map(a => a.trim()).join('、');
  return [name, author !== name && author].filter(Boolean).join(' · ');
}

// Use technical identifiers only inside the picker, and only for a remaining tie.
function discoveryVersionLabels(entries) {
  const labels = entries.map(entry => readableEdition(entry) || '未命名来源');
  return entries.map(({item}, index) => {
    const label = labels[index];
    const peers = entries.filter((_, i) => i !== index && labels[i] === label);
    if (!peers.length) return label;
    const suffix = [];
    if (peers.some(other => other.item.source !== item.source)) suffix.push(item.source);
    if (peers.some(other => other.item.source === item.source)) suffix.push(item.url || item.key);
    return [label, ...suffix].join(' · ');
  });
}

window.DiscoveryQuickActions = (() => {
  'use strict';
  const cards = new WeakMap();
  const writes = new Map();
  let active, hold, suppressTap = false;

  function mangaPath(item) {
    return '/api/manga/favorites/' + encodeURIComponent(item.source) + '/' + encodeURIComponent(item.key);
  }

  // Serialize only the same durable edition. HTTP always receives the original transport and ID.
  function pendingKey(item) {
    if (item.kind === 'novel') return JSON.stringify(['novel', item.source, item.url]);
    const source = item.source === 'copymanga_web' ? 'copymanga' : item.source;
    const id = source === 'jm' ? item.key.trim().replace(/^(?:jm)?\s*(\d+)$/i, '$1') : item.key;
    return JSON.stringify(['manga', source, id]);
  }

  async function membership(item) {
    const pending = writes.get(pendingKey(item));
    if (pending) await Promise.allSettled([pending]);
    if (item.kind === 'manga') {
      const data = await requestJSON(mangaPath(item));
      if (typeof data.favorite !== 'boolean' || data.error) throw new Error(data.error || '收藏状态无法确认');
      return data.favorite;
    }
    const query = new URLSearchParams({manual_only:'1', kind:'novel', source:item.source, url:item.url});
    const data = await requestJSON('/api/shelves?' + query);
    const later = data.groups?.find(g => g.id === 'later');
    if (!later) throw new Error(data.error || '稍后读分组暂不可用');
    if (typeof later.contains !== 'boolean') throw new Error('稍后读状态无法确认');
    return later.contains;
  }

  async function save(item, add) {
    let data;
    if (add) {
      const destination = item.kind === 'manga' ? {favorite:true} : {id:'later'};
      data = await requestJSON('/api/shelves/batch', {method:'POST', body:{...destination, items:[item]}});
      if (data.total !== 1 || ![0, 1].includes(data.added) || data.existing !== 1 - data.added) {
        throw new Error(data.error || '保存结果无法确认');
      }
    } else if (item.kind === 'novel') {
      data = await requestJSON('/api/shelves', {method:'POST', body:{op:'remove', id:'later', item}});
    } else {
      data = await requestJSON(mangaPath(item), {method:'DELETE'});
    }
    if (data.ok !== true || data.error) throw new Error(data.error || '保存结果无法确认');
  }

  function button(label) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn small';
    b.textContent = label;
    return b;
  }

  function close(restoreFocus = false) {
    if (!active) return;
    const {panel, opener, sizes, changes} = active;
    active = null;
    sizes.disconnect();
    changes.disconnect();
    panel.remove();
    opener.removeAttribute('aria-controls');
    opener.setAttribute('aria-expanded', 'false');
    if (restoreFocus && opener.isConnected) opener.focus({preventScroll:true});
  }

  function controls(container, item) {
    const manga = item.kind === 'manga';
    const action = button('');
    const status = document.createElement('span');
    status.setAttribute('role', 'status');
    container.replaceChildren(status, action);
    let saved;
    function ready(message) {
      status.textContent = message;
      status.dataset.state = saved ? 'saved' : 'idle';
      action.classList.toggle('primary', !saved);
      action.textContent = manga ? (saved ? '取消收藏' : '收藏漫画') : (saved ? '移出稍后读' : '加入稍后读');
      action.removeAttribute('aria-disabled');
      action.onclick = persist;
    }
    async function read() {
      status.textContent = '正在读取状态…';
      action.hidden = true;
      try {
        saved = await membership(item);
        ready(manga ? (saved ? '已收藏' : '未收藏') : (saved ? '已在稍后读' : '未加入稍后读'));
      } catch (err) {
        status.textContent = err.message;
        status.dataset.state = 'error';
        action.textContent = '重试读取';
        action.onclick = read;
      } finally { action.hidden = false; }
    }
    async function persist() {
      if (action.getAttribute('aria-disabled') === 'true') return;
      action.setAttribute('aria-disabled', 'true');
      delete status.dataset.state;
      status.textContent = '正在保存…';
      const write = save(item, !saved);
      const key = pendingKey(item);
      writes.set(key, write);
      try {
        await write;
        saved = !saved;
        ready(manga ? (saved ? '已收藏' : '已取消收藏') : (saved ? '已加入稍后读' : '已移出稍后读'));
      } catch (err) {
        status.textContent = err.message;
        status.dataset.state = 'error';
        action.textContent = '重试' + (manga ? (saved ? '取消收藏' : '收藏') : (saved ? '移出' : '加入'));
        action.removeAttribute('aria-disabled');
      } finally { writes.delete(key); }
    }
    // Each opening and edition owns fresh nodes. Late responses only touch those nodes.
    read();
  }

  const narrow = matchMedia('(max-width: 600px)');

  function position() {
    if (!active) return;
    const {panel, opener, offset} = active;
    if (!opener.getClientRects().length) { close(); return; }
    if (narrow.matches) {
      panel.style.removeProperty('left');
      panel.style.removeProperty('top');
      return;
    }
    const anchor = opener.getBoundingClientRect();
    const box = panel.getBoundingClientRect();
    const left = offset ? anchor.left + offset.x : anchor.left;
    const above = offset ? anchor.top + offset.y : anchor.top;
    const below = offset ? above : anchor.bottom;
    const margin = 10, gap = 6;
    const maxLeft = document.documentElement.clientWidth - margin - box.width;
    const maxTop = window.innerHeight - margin - box.height;
    const top = below + gap <= maxTop ? below + gap : above - gap - box.height;
    panel.style.left = Math.max(margin, Math.min(left, maxLeft)) + 'px';
    panel.style.top = Math.max(margin, Math.min(top, maxTop)) + 'px';
  }

  function open(binding, pointer) {
    const {opener, editions, title} = binding;
    if (!opener.isConnected) return;
    close();
    const entries = editions();
    const panel = document.createElement('div');
    panel.className = 'work-action-panel';
    panel.id = 'work-action-dialog';
    panel.tabIndex = -1;
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-labelledby', 'work-action-title');
    const header = document.createElement('header');
    const heading = document.createElement('h3');
    heading.id = 'work-action-title';
    heading.textContent = title || '未命名作品';
    const dismiss = button('×');
    dismiss.classList.add('work-action-close');
    dismiss.setAttribute('aria-label', '关闭作品操作');
    dismiss.onclick = () => close(true);
    header.append(heading, dismiss);
    panel.append(header);
    const body = document.createElement('div');
    body.className = 'work-action-state';
    if (entries.length > 1) {
      const select = document.createElement('select');
      select.setAttribute('aria-label', '选择操作版本');
      select.add(new Option('请选择版本', ''));
      discoveryVersionLabels(entries).forEach((label, i) => select.add(new Option(label, String(i))));
      select.value = binding.choice ?? '';
      const choose = () => {
        binding.choice = select.value;
        if (select.value === '') body.replaceChildren();
        else controls(body, entries[Number(select.value)].item);
      };
      select.onchange = choose;
      panel.append(select);
      choose();
    } else if (entries.length) {
      const meta = document.createElement('p');
      meta.textContent = readableEdition(entries[0]);
      if (meta.textContent) panel.append(meta);
      controls(body, entries[0].item);
    } else {
      body.textContent = '缺少来源或作品标识，无法操作此版本。';
    }
    panel.append(body);
    document.body.append(panel);
    opener.setAttribute('aria-expanded', 'true');
    opener.setAttribute('aria-controls', panel.id);
    const rect = opener.getBoundingClientRect();
    const offset = pointer && {x:pointer.clientX - rect.left, y:pointer.clientY - rect.top};
    const sizes = new ResizeObserver(position);
    const changes = new MutationObserver(position);
    active = {panel, opener, offset, sizes, changes, anchor:rect, scrollX, scrollY, edition:entries.length === 1 ? pendingKey(entries[0].item) : null};
    sizes.observe(opener);
    sizes.observe(panel);
    // A stream can reorder rows or replace the anchor without scrolling the page.
    changes.observe(document.body, {childList:true, subtree:true});
    position();
    (panel.querySelector('select') || panel).focus({preventScroll:true});
  }

  function bind(card, host, title, editions) {
    const previous = cards.get(card);
    if (previous && active?.opener === previous.opener) {
      const entries = editions();
      if (entries.length === 1 && pendingKey(entries[0].item) === active.edition) {
        previous.editions = editions;
        host.append(previous.opener);
        return;
      }
      close();
    }
    const opener = button('⋯');
    opener.classList.add('work-action-open');
    opener.setAttribute('aria-label', '作品操作：' + title);
    opener.title = '作品操作';
    opener.setAttribute('aria-expanded', 'false');
    opener.setAttribute('aria-haspopup', 'dialog');
    const binding = {opener, editions, title};
    host.append(opener);
    cards.set(card, binding);
    card.classList.add('work-action-card');
    opener.onclick = () => active?.opener === opener ? close(true) : open(binding);
  }

  function target(event) {
    const card = event.target.closest?.('.work-action-card');
    if (!card || event.target.closest('button, select, input, textarea, .work-action-panel')) return;
    return cards.get(card);
  }
  function cancelHold() {
    if (hold) clearTimeout(hold.timer);
    hold = null;
  }
  document.addEventListener('pointerdown', e => {
    cancelHold();
    suppressTap = false;
    const binding = target(e);
    if (e.pointerType !== 'touch' || !e.isPrimary || !binding) return;
    hold = {id:e.pointerId, x:e.clientX, y:e.clientY, timer:setTimeout(() => {
      suppressTap = true;
      open(binding);
    }, 520)};
  }, {passive:true});
  document.addEventListener('pointermove', e => {
    if (hold?.id === e.pointerId && Math.hypot(e.clientX - hold.x, e.clientY - hold.y) > 9) cancelHold();
  }, {passive:true});
  for (const type of ['pointerup', 'pointercancel']) {
    window.addEventListener(type, cancelHold, {capture:true, passive:true});
  }
  window.addEventListener('scroll', e => {
    cancelHold();
    if (!active || active.panel.contains(e.target)) return;
    // Focusing or tapping a result can queue a scroll event before its popup opens.
    const rect = active.opener.getBoundingClientRect();
    if (active.scrollY !== scrollY || active.scrollX !== scrollX ||
        rect.top !== active.anchor.top || rect.left !== active.anchor.left) {
      close(active.panel.contains(document.activeElement));
    }
  }, {capture:true, passive:true});
  window.addEventListener('resize', position);
  document.addEventListener('focusin', e => {
    if (active && active.opener !== e.target && !active.panel.contains(e.target)) close();
  });
  document.addEventListener('contextmenu', e => {
    const binding = target(e);
    if (!binding) return;
    e.preventDefault();
    // Touch has its own timer and movement threshold. Ignore native touch callouts.
    if (e.pointerType !== 'touch' && !hold && !suppressTap) open(binding, e);
  });
  // A completed touch hold also synthesizes a mouse press. Keep focus in the popup.
  document.addEventListener('mousedown', e => {
    if (suppressTap) e.preventDefault();
  }, true);
  document.addEventListener('click', e => {
    if (suppressTap && e.detail) {
      suppressTap = false;
      e.preventDefault();
      e.stopImmediatePropagation();
    } else if (active && !active.panel.contains(e.target) && active.opener !== e.target) {
      close();
    }
  }, true);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && active) {
      e.preventDefault();
      e.stopPropagation();
      close(true);
    } else if (e.key === 'Tab' && active?.panel.contains(e.target)) {
      const controls = active.panel.querySelectorAll('select, button:not([hidden])');
      const leaving = e.shiftKey ? e.target === controls[0] || e.target === active.panel
        : e.target === controls[controls.length - 1];
      if (leaving) {
        // Resume the list's tab sequence at the opener, even though the popup lives on body.
        close(true);
        if (e.shiftKey) e.preventDefault();
      }
    } else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
      const binding = cards.get(e.target.closest?.('.work-action-card'));
      if (binding) { e.preventDefault(); open(binding); }
    }
  }, true);
  document.addEventListener('change', e => {
    if (active && !active.panel.contains(e.target)) close();
  });
  window.addEventListener('pagehide', () => { cancelHold(); close(); });

  function mangaCard(link, group) {
    const card = document.createElement('div');
    card.className = 'manga-action-card';
    card.append(link);
    bind(card, card, group.title || '漫画', () => discoveryEditions('manga', group));
    return card;
  }
  return {bind, mangaCard};
})();
