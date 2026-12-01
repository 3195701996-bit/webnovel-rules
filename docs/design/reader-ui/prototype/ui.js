(() => {
  "use strict";

  // 本文件是设计提案。作品、章节、磁盘缓存和任务均为合成样例，只在当前文档内生效。
  // 现状对照：templates/library.html（收藏与本地入口）、templates/manga_detail.html
  // 的 continueRead/openReader（章身份与页码）、templates/manga_reader.html 的 reader-progress。
  // 触摸参考 android/app/src/main/java/com/webnovel/mobile/MangaScreens.kt 的
  // isReaderControlHotZone 与 READER_CONTROLS_IDLE_HIDE_MS。浏览器使用原生链接与历史记录。
  const books = [
    { id: "wine", title: "社長與酒與星", cover: ["社長", "與酒", "與星"], type: "漫画", source: "星野书房", tag: "都市", updated: "2026-11-30", total: 42, cached: 41, pages: 20 },
    { id: "tide", title: "潮汐手记", cover: ["潮汐", "手记"], type: "漫画", source: "星野书房", tag: "旅行", updated: "2026-11-26", total: 6, cached: 2, pages: 12 },
    { id: "station", title: "北站来信", cover: ["北站", "来信"], type: "漫画", source: "纸上文库", tag: "都市", updated: "2026-11-28", total: 8, cached: 0, pages: 16 },
    { id: "rain", title: "雨夜留声", cover: ["雨夜", "留声"], type: "小说", source: "纸上文库", tag: "悬疑", updated: "2026-12-01", total: 12, cached: 1, pages: 8 },
  ];
  const numbers = n => Array.from({ length: n }, (_, i) => i + 1);
  const byId = new Map(books.map(book => [book.id, book]));
  const disk = new Map(books.map(book => [book.id, new Set(numbers(book.cached))]));
  // 对照 server/manga_api.py 的 _favorite_unread。样例章号是作品内稳定 ID，与排序无关。
  const readChapters = new Map(books.map(book => [book.id, new Set()]));
  readChapters.set("wine", new Set([...numbers(38), 41]));
  readChapters.get("rain").add(1);
  const favorites = new Set(["wine", "tide"]);
  const recent = new Map([["rain", { chapter: 1, page: 2 }], ["wine", { chapter: 41, page: 8 }]]);
  const settings = { autoHide: true, newest: true };
  const tasks = [
    { bookId: "tide", chapter: 3, status: "paused", percent: 25 },
    { bookId: "tide", chapter: 4, status: "failed", percent: 50 },
  ];
  const shelfNames = { recent: "最近阅读", favorites: "收藏", downloaded: "已下载" };
  const home = "/detail/wine/online";
  const shell = document.querySelector(".shell");
  const nav = shell.querySelector(".nav");
  const main = document.querySelector("#main");
  const management = document.querySelector("#management");
  const dialog = document.querySelector("#confirm-dialog");
  const notice = document.querySelector("#notice");
  let route;
  let selection = new Set();
  let readerTimer;
  let downloadTimer;
  let noticeTimer;
  let readerPress;
  let readerControlsOpen = false;
  let readerPage = 1;
  let readerAdjusting = false;
  let seekPreview = null;
  let seekCancelled = false;
  let pendingRemoval = null;
  const chapterName = (book, number) => `第 ${number} ${book.type === "漫画" ? "话" : "章"}`;
  const escape = value => String(value).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
  function url(path, values = {}) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(values)) {
      if (value !== "" && value != null) params.set(key, value);
    }
    return `#${path}${params.size ? `?${params}` : ""}`;
  }
  function link(href, label, className = "", attrs = "") {
    return `<a href="${escape(href)}" class="${className}" ${attrs}>${escape(label)}</a>`;
  }
  function button(action, label, className = "", attrs = "") {
    return `<button type="button" data-action="${action}" class="${className}" ${attrs}>${escape(label)}</button>`;
  }
  function back(fallback, label = "返回") {
    return link(history.state?.previous || fallback, label, "back", `data-back aria-label="${escape(label)}"`);
  }
  function pathFor(book, mode, origin = route.origin) {
    return url(`/detail/${book.id}/${mode}`, { origin });
  }
  function readerLink(book, mode, chapter, page = 1) {
    return url(`/read/${book.id}/${mode}/${chapter}`, { page, origin: route.origin });
  }
  function currentUrl(changes) {
    // 地址栏先于 hashchange 更新，快速连续操作时取当前地址。
    const current = parseRoute();
    return url(current.path, { ...Object.fromEntries(current.params), ...changes });
  }
  function cover(book, showUnread = false) {
    let accessibility = 'aria-hidden="true"';
    let badge = "";
    if (showUnread) {
      const read = readChapters.get(book.id);
      const unread = catalogChapters(book, "online").filter(chapter => !read.has(chapter)).length;
      const unit = book.type === "漫画" ? "话" : "章";
      accessibility = `role="img" aria-label="${unread} ${unit}未读"`;
      badge = `<small class="badge unread-badge">未读 ${unread}</small><br>`;
    }
    return `<span class="cover" ${accessibility}>${badge}${book.cover.map(line => `<span class="cover-line">${line}</span>`).join("<br>")}</span>`;
  }
  function toolbar(title, fallback) {
    return `<header class="toolbar">${fallback ? back(fallback) : ""}<h1>${escape(title)}</h1></header>`;
  }
  function inform(message) {
    clearTimeout(noticeTimer);
    notice.textContent = message;
    noticeTimer = setTimeout(() => { notice.textContent = ""; }, 3500);
  }
  function parseRoute() {
    const [path, query] = (location.hash.slice(1) || home).split("?");
    const [, screen, key, mode, chapterText] = path.split("/");
    const params = new URLSearchParams(query);
    const rawOrigin = params.get("origin") || "/browse";
    const origin = /^\/(?:shelf\/(?:recent|favorites|downloaded)|browse(?:\?[^#]*)?|downloads)$/.test(rawOrigin) ? rawOrigin : "/browse";
    const book = byId.get(key);
    const catalog = mode === "local" || mode === "online";
    const chapter = Number(chapterText);
    const validPaths = {
      shelf: Object.hasOwn(shelfNames, key) && path === `/shelf/${key}`,
      detail: book && catalog && path === `/detail/${key}/${mode}`,
      read: book && catalog && Number.isInteger(chapter) && chapter >= 1 && chapter <= book.total && path === `/read/${key}/${mode}/${chapter}`,
      browse: path === "/browse", settings: path === "/settings", downloads: path === "/downloads",
    };
    const valid = Object.hasOwn(validPaths, screen) && validPaths[screen];
    const managing = valid && params.get("manage") === "1" && (screen === "shelf" || (screen === "detail" && mode === "local"));
    return { screen: valid ? screen : "missing", key, mode, chapter, book, params, path, origin, managing };
  }
  function updateLayout() {
    const compact = !matchMedia("(min-width: 600px)").matches;
    shell.dataset.layout = compact ? "compact" : matchMedia("(min-width: 1200px)").matches ? "sidebar" : "rail";
    shell.dataset.split = String(route.screen === "detail" && matchMedia("(min-width: 840px) and (min-height: 600px)").matches);
    shell.dataset.screen = route.screen;
    shell.dataset.mode = route.managing ? "manage" : "normal";
    nav.hidden = route.managing || route.screen === "read" || (compact && ["detail", "missing"].includes(route.screen));
    management.hidden = !route.managing;
    const primary = ["detail", "read"].includes(route.screen) ? route.origin.split(/[/?]/)[1] : route.screen;
    for (const a of nav.querySelectorAll("a")) {
      if (a.hash.split("/")[1] === primary) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    }
  }
  function shelfBooks() {
    if (route.key === "recent") return [...recent.keys()].reverse().map(id => byId.get(id));
    if (route.key === "favorites") {
      return books.filter(book => favorites.has(book.id)).sort((a, b) => b.updated.localeCompare(a.updated));
    }
    return books.filter(book => disk.get(book.id).size > 0);
  }
  function bookMeta(book, context) {
    const progress = recent.get(book.id);
    if (context === "recent" && progress) return `${chapterName(book, progress.chapter)} · 第 ${progress.page} 页`;
    if (context === "downloaded") return `本地 ${disk.get(book.id).size} ${book.type === "漫画" ? "话" : "章"}`;
    if (context === "favorites") return `${book.tag} · 更新于 <time datetime="${book.updated}">${book.updated}</time>`;
    return `${book.tag} · ${book.source}`;
  }
  function bookRow(book, context, origin) {
    const mode = context === "downloaded" ? "local" : "online";
    const content = `${cover(book, context === "favorites")}<span class="book-copy"><strong>${book.title}</strong><small>${bookMeta(book, context)}</small></span>`;
    return route.managing
      ? `<li class="book-row"><label><input type="checkbox" data-select="${book.id}">${content}</label></li>`
      : `<li class="book-row"><a href="${escape(pathFor(book, mode, origin))}">${content}</a></li>`;
  }
  function renderShelf() {
    const list = shelfBooks();
    const tabs = Object.entries(shelfNames).map(([key, label]) =>
      link(url(`/shelf/${key}`), label, "tab", route.key === key ? 'aria-current="page"' : "")).join("");
    return `${toolbar(route.managing ? `管理${shelfNames[route.key]}` : "书架")}
      ${route.managing ? "" : `<nav class="tabs" aria-label="书架分类">${tabs}</nav>`}
      <section aria-label="${shelfNames[route.key]}">
        ${!route.managing && list.length ? `<div class="action-row">${link(currentUrl({ manage: 1 }), "管理")}</div>` : ""}
        ${list.length ? `<ul class="book-list">${list.map(book => bookRow(book, route.key, route.path)).join("")}</ul>`
          : `<p class="empty">暂无${shelfNames[route.key]}作品。</p>${link("#/browse", "去浏览")}`}
      </section>`;
  }
  function browseState() {
    const type = route.params.get("type") === "小说" ? "小说" : "漫画";
    const sources = [...new Set(books.filter(b => b.type === type).map(b => b.source))];
    const requestedSource = route.params.get("source");
    const source = sources.includes(requestedSource) ? requestedSource : sources[0];
    const query = (route.params.get("q") || "").trim();
    const matches = books.filter(b => b.type === type && b.source === source && b.title.includes(query));
    const tags = [...new Set(matches.map(b => b.tag))];
    const tag = tags.includes(route.params.get("tag")) ? route.params.get("tag") : "";
    return { type, sources, source, query, matches, tags, tag };
  }
  function options(values, selected) {
    return values.map(([value, label]) =>
      `<option value="${escape(value)}"${value === selected ? " selected" : ""}>${escape(label)}</option>`).join("");
  }
  function renderBrowse() {
    const b = browseState();
    const tabs = ["漫画", "小说"].map(type => link(url("/browse", { type }), type, "tab", b.type === type ? 'aria-current="page"' : "")).join("");
    const shown = b.matches.filter(book => !b.tag || book.tag === b.tag);
    const origin = location.hash.slice(1);
    return `${toolbar("浏览")}<nav class="tabs" aria-label="作品类型">${tabs}</nav>
      <form class="search-form" id="browse-search" role="search">
        <label>来源<select id="browse-source">${options(b.sources.map(s => [s, s]), b.source)}</select></label>
        <label>搜索标题<input type="search" id="browse-query" value="${escape(b.query)}" placeholder="输入作品名"></label>
        <button class="primary">搜索</button>
      </form>
      <section aria-labelledby="results-heading"><h2 id="results-heading">${escape(b.source)} · 搜索结果</h2>
        <label>筛选当前结果的分类<select id="browse-tag">${options([["", "全部分类"], ...b.tags.map(t => [t, t])], b.tag)}</select></label>
        ${shown.length ? `<ul class="book-list">${shown.map(book => bookRow(book, "browse", origin)).join("")}</ul>`
          : `<p class="empty">当前来源没有匹配的标题。</p>${link(url("/browse", { type: b.type, source: b.source }), "清除搜索")}`}
      </section>`;
  }

  function catalogChapters(book, mode) {
    return mode === "local" ? [...disk.get(book.id)].sort((a, b) => a - b) : numbers(book.total);
  }
  function chapterRow(book, number) {
    const local = disk.get(book.id).has(number);
    const progress = recent.get(book.id);
    const label = chapterName(book, number);
    const state = local ? "已下载" : "在线";
    const current = progress?.chapter === number;
    const readingState = current ? `在读 · 第 ${progress.page} 页` : readChapters.get(book.id).has(number) ? "已读" : "未读";
    const isNew = book.id === "wine" && number === 42;
    const content = `<span class="chapter-title">${label}${isNew ? ' <small class="badge">新</small>' : ""}</span><small class="chapter-meta">${state} · ${readingState}</small>`;
    return route.managing
      ? `<li class="chapter-row"><label><input type="checkbox" data-select="${number}">${content}</label></li>`
      : `<li class="chapter-row"><a ${current ? 'aria-current="location"' : ""} href="${escape(readerLink(book, route.mode, number))}">${content}</a></li>`;
  }
  function renderDetail() {
    const { book, mode } = route;
    const local = mode === "local";
    const chapters = catalogChapters(book, mode);
    const saved = recent.get(book.id);
    const canResume = saved && chapters.includes(saved.chapter);
    const count = disk.get(book.id).size;
    const next = !local && chapters.find(ch => !disk.get(book.id).has(ch));
    const ordering = route.params.get("order");
    const newest = ordering ? ordering === "desc" : settings.newest;
    const rows = newest ? chapters.slice().reverse() : chapters;
    const unit = book.type === "漫画" ? "话" : "章";
    const resume = canResume ? `继续阅读 · ${chapterName(book, saved.chapter)}第 ${saved.page} 页` : "开始阅读";
    const currentTask = tasks.find(t => t.bookId === book.id && t.chapter === next);
    const online = link(pathFor(book, "online"), "查看完整目录", "online-link");
    const catalogTitle = local ? "本地目录" : "章节目录";
    const addDownload = next && (currentTask
      ? link("#/downloads", "查看下载任务")
      : button("queue", `下载${chapterName(book, next)}`, "", `data-chapter="${next}"`));
    const controls = `<div class="action-row">
        ${chapters.length ? link(readerLink(book, mode, canResume ? saved.chapter : chapters[0], canResume ? saved.page : 1), resume, "primary") : ""}
        ${local ? online : button("favorite", favorites.has(book.id) ? "已收藏" : "收藏", "", `aria-pressed="${favorites.has(book.id)}"`)}
      </div><div class="action-row">
        ${local && count ? link(currentUrl({ manage: 1 }), "管理已下载") : ""}
        ${!local && count ? link(pathFor(book, "local"), "查看本地目录") : ""}
        ${addDownload || ""}
      </div>`;
    return `${toolbar(route.managing ? "管理已下载" : `${local ? "本地" : "在线"}详情`, route.managing ? null : `#${route.origin}`)}
      <div class="detail-layout">
        <section class="book-summary" aria-labelledby="book-title">
          ${cover(book)}<div class="book-info">
            <h2 id="book-title">${book.title}</h2>
            <p class="book-meta">${book.type} · ${book.tag} · ${book.source}（样例）</p>
            <p>${local ? `磁盘上有 ${count} ${unit}` : `连载至${chapterName(book, book.total)} · 已下载 ${count} ${unit}`}</p>
            ${route.managing ? "" : controls}
          </div>
        </section>
        <section class="chapter-list" aria-labelledby="catalog-title">
          <header class="catalog-head"><h2 id="catalog-title">${catalogTitle}</h2>
            ${!route.managing && canResume ? button("locate-current", "定位在读") : ""}
            ${!route.managing && chapters.length > 1 ? link(currentUrl({ order: newest ? "asc" : "desc" }), newest ? "改为正序" : "改为倒序", "order-link", "data-order") : ""}
          </header>
          ${rows.length ? `<ol class="chapter-rows">${rows.map(n => chapterRow(book, n)).join("")}</ol>` : '<p class="empty">本地暂无章节。</p>'}
        </section>
      </div>`;
  }
  function renderReader() {
    const { book, mode, chapter } = route;
    const catalog = catalogChapters(book, mode);
    if (!catalog.includes(chapter)) {
      return `${toolbar("本地章节已移除", pathFor(book, "local"))}<p>此章已不在样例磁盘中。</p>${link(pathFor(book, "online"), "查看完整目录")}`;
    }
    const position = catalog.indexOf(chapter);
    const sibling = (adjacent, label) => adjacent
      ? link(readerLink(book, mode, adjacent), label)
      : `<button type="button" disabled>${label}</button>`;
    const source = disk.get(book.id).has(chapter) ? "本地缓存" : "在线样例";
    return `<article class="reader" aria-label="阅读器" data-source="${disk.get(book.id).has(chapter) ? "local" : "online"}">
      <header class="reader-top" id="reader-top" ${readerControlsOpen ? "" : "hidden"}>
        ${back(pathFor(book, mode))}<h1>${book.title} · ${chapterName(book, chapter)}</h1><small>${source}</small>
      </header>
      <div class="reader-stage" id="reader-stage" aria-label="阅读页">
        <div class="reader-page"><small>${book.type}排版样例 · ${source}</small>
          <h2>${chapterName(book, chapter)}</h2><p id="page-text"></p><p id="page-number"></p>
        </div>
        ${button("reader-center", "阅读工具", "reader-center", `aria-label="显示或收起阅读工具" aria-controls="reader-top reader-bottom" aria-expanded="${readerControlsOpen}"`)}
      </div>
      <footer class="reader-bottom" id="reader-bottom" ${readerControlsOpen ? "" : "hidden"}>
        <div class="action-row">${button("prev-page", "上一页")}<label for="reader-progress">阅读进度</label>
          <input type="range" id="reader-progress" min="1" max="${book.pages}" value="${readerPage}" step="1">
          <output for="reader-progress" id="reader-output"></output>${button("next-page", "下一页")}</div>
        <nav class="action-row" aria-label="章节导航">${sibling(catalog[position - 1], "上一章")}
          ${link(pathFor(book, mode), mode === "local" ? "本地目录" : "完整目录")}
          ${sibling(catalog[position + 1], "下一章")}</nav>
      </footer>
    </article>`;
  }
  function displaySeek(page, preview = false) {
    const range = main.querySelector("#reader-progress");
    range.value = page;
    range.setAttribute("aria-valuetext", `${preview ? "预览" : ""}第 ${page} 页，共 ${route.book.pages} 页`);
    main.querySelector("#reader-output").value = `${preview ? "预览 " : ""}第 ${page} / ${route.book.pages} 页`;
  }
  function cancelSeek() {
    seekPreview = null;
    seekCancelled = true;
    displaySeek(readerPage);
  }
  function refreshReaderPage() {
    const { book } = route;
    displaySeek(readerPage);
    main.querySelector("#page-number").textContent = `第 ${readerPage} / ${book.pages} 页`;
    const excerpts = book.type === "漫画"
      ? ["街灯亮起，夜班的电车驶过窗前。", "她合上笔记，望向玻璃上的微光。", "两人停在路口，等最后一班车。"]
      : ["雨声渐密，窗台上的信封还留着水痕。", "她读到落款，抬头看了一眼旧钟。", "楼下的脚步越过门口，向街角去了。"];
    main.querySelector("#page-text").textContent = excerpts[(readerPage - 1) % excerpts.length];
    main.querySelector('[data-action="prev-page"]').disabled = readerPage === 1;
    main.querySelector('[data-action="next-page"]').disabled = readerPage === book.pages;
  }
  function rememberPage() {
    const { book, chapter } = route;
    readChapters.get(book.id).add(chapter);
    recent.delete(book.id);
    recent.set(book.id, { chapter, page: readerPage });
  }
  function turnPage(value) {
    const page = Math.max(1, Math.min(route.book.pages, value));
    seekPreview = null;
    if (page !== readerPage) {
      readerPage = page;
      history.replaceState(history.state, "", currentUrl({ page }));
      route = parseRoute();
      rememberPage();
    }
    refreshReaderPage();
    scheduleHide();
  }
  function setReaderControls(open) {
    const center = main.querySelector(".reader-center");
    if (!center) return;
    if (!open && seekPreview !== null) cancelSeek();
    readerControlsOpen = open;
    if (!open && (main.querySelector(".reader-top").contains(document.activeElement) || main.querySelector(".reader-bottom").contains(document.activeElement))) {
      center.focus({ preventScroll: true });
    }
    main.querySelector(".reader-top").hidden = !open;
    main.querySelector(".reader-bottom").hidden = !open;
    center.setAttribute("aria-expanded", String(open));
    scheduleHide();
  }
  function scheduleHide() {
    clearTimeout(readerTimer);
    if (!readerControlsOpen || !settings.autoHide || readerAdjusting) return;
    readerTimer = setTimeout(() => {
      // 保留键盘操作焦点，离开工具区后重新计时。
      const focused = document.activeElement;
      if (focused?.closest(".reader-top, .reader-bottom") && focused.matches(":focus-visible")) return;
      setReaderControls(false);
    }, 4000);
  }
  function renderDownloads() {
    const labels = { running: "下载中", paused: "已暂停", failed: "模拟传输中断", done: "已完成" };
    const rows = tasks.map(task => {
      const book = byId.get(task.bookId);
      const attrs = `data-book="${book.id}" data-chapter="${task.chapter}"`;
      const action = { running: "暂停", paused: "继续", failed: "重试" }[task.status];
      return `<li class="task-row" data-task="${book.id}-${task.chapter}"><strong>${book.title} · ${chapterName(book, task.chapter)}</strong>
        <span data-task-status>${labels[task.status]} · ${task.percent}%</span>
        <progress max="100" value="${task.percent}" aria-label="下载进度">${task.percent}%</progress>
        <div class="action-row">${task.status === "done" ? link(pathFor(book, "local", "/downloads"), "查看本地目录")
          : `${button("task-toggle", action, "", attrs)}${button("task-cancel", "取消任务", "", attrs)}`}</div></li>`;
    });
    return `${toolbar("下载")}<p>样例任务在当前页面内模拟下载。</p>
      ${rows.length ? `<ul class="task-list">${rows.join("")}</ul>` : '<p class="empty">暂无下载任务。</p>'}
      ${link("#/shelf/downloaded", "查看已下载作品")}`;
  }
  function advanceDownloads() {
    let finished = false;
    for (const task of tasks.filter(t => t.status === "running")) {
      task.percent = Math.min(100, task.percent + 25);
      if (task.percent === 100) {
        finished = true;
        task.status = "done";
        disk.get(task.bookId).add(task.chapter);
        if ((route.book?.id === task.bookId && !route.managing && route.screen === "detail") ||
            (route.screen === "shelf" && route.key === "downloaded" && !route.managing)) paint();
      } else if (route.screen === "downloads") {
        const row = main.querySelector(`[data-task="${task.bookId}-${task.chapter}"]`);
        row.querySelector("progress").value = task.percent;
        row.querySelector("[data-task-status]").textContent = `下载中 · ${task.percent}%`;
      }
    }
    if (finished && route.screen === "downloads") paint();
    if (!tasks.some(t => t.status === "running")) {
      clearInterval(downloadTimer);
      downloadTimer = null;
    }
  }
  function startDownloads() {
    if (!downloadTimer) downloadTimer = setInterval(advanceDownloads, 1000);
  }
  function renderSettings() {
    return `${toolbar("设置")}<section aria-labelledby="reading-settings"><h2 id="reading-settings">阅读偏好</h2>
      <label class="setting-row"><input type="checkbox" id="auto-hide" ${settings.autoHide ? "checked" : ""}>阅读工具闲置 4 秒后收起</label>
      <label class="setting-row">目录默认顺序<select id="chapter-order">${options([["desc", "最新在前"], ["asc", "最早在前"]], settings.newest ? "desc" : "asc")}</select></label>
      </section><section aria-labelledby="sample-settings"><h2 id="sample-settings">关于此原型</h2>
        <p>作品目录、阅读页和磁盘内容均为合成样例。刷新可恢复初始数据。</p></section>`;
  }

  function removalLabel(scope, count) {
    switch (scope) {
      case "chapters": return `删除 ${count} ${route.book.type === "漫画" ? "话" : "章"}`;
      case "downloaded": return `删除 ${count} 部作品的本地文件`;
      case "favorites": return `取消收藏 ${count} 部作品`;
      case "recent": return `删除 ${count} 条阅读记录`;
    }
  }
  function refreshManagement() {
    if (!route.managing) {
      management.replaceChildren();
      return;
    }
    const boxes = [...main.querySelectorAll("[data-select]")];
    for (const box of boxes) box.checked = selection.has(box.dataset.select);
    const all = boxes.length > 0 && boxes.every(box => box.checked);
    if (!management.childElementCount) {
      management.innerHTML = `${back(currentUrl({ manage: null }), "取消管理")}
        <span class="selection-count" role="status"></span>
        ${button("select-all", "全选")}${button("remove", "删除", "danger")}`;
    }
    management.querySelector(".selection-count").textContent = `已选 ${selection.size} 项`;
    const selectAll = management.querySelector('[data-action="select-all"]');
    selectAll.textContent = all ? "取消全选" : "全选";
    selectAll.disabled = !boxes.length;
    const remove = management.querySelector('[data-action="remove"]');
    remove.disabled = !selection.size;
    remove.textContent = removalLabel(route.screen === "detail" ? "chapters" : route.key, selection.size);
  }
  function askRemoval() {
    if (!route.managing || !selection.size) return;
    const scope = route.screen === "detail" ? "chapters" : route.key;
    const count = selection.size;
    const descriptions = {
      chapters: `删除《${route.book?.title}》选中的本地章节？收藏和阅读记录会保留。`,
      downloaded: `删除选中的 ${count} 部作品的本地章节？收藏和阅读记录会保留。`,
      favorites: `移除选中的 ${count} 部收藏？已下载章节和阅读记录会保留。`,
      recent: `删除选中的 ${count} 条阅读记录？已下载章节和收藏会保留。`,
    };
    pendingRemoval = { scope, keys: [...selection], hash: location.hash };
    document.querySelector("#confirm-title").textContent = scope === "favorites" ? "确认取消收藏" : "确认删除";
    document.querySelector("#confirm-action").textContent = removalLabel(scope, count);
    document.querySelector("#confirm-message").textContent = descriptions[scope];
    dialog.returnValue = "cancel";
    dialog.showModal();
  }
  function forgetCache(bookId, chapters) {
    for (const n of chapters) disk.get(bookId).delete(n);
    for (let i = tasks.length - 1; i >= 0; i--) {
      const t = tasks[i];
      if (t.status === "done" && t.bookId === bookId && chapters.includes(t.chapter)) tasks.splice(i, 1);
    }
  }
  function exitManagement() {
    if (history.state?.previous) history.back();
    else location.replace(currentUrl({ manage: null }));
  }
  dialog.addEventListener("close", () => {
    const removal = pendingRemoval;
    pendingRemoval = null;
    if (!removal || removal.hash !== location.hash || dialog.returnValue !== "delete") return;
    const { scope, keys } = removal;
    if (scope === "chapters") forgetCache(route.book.id, keys.map(Number));
    if (scope === "downloaded") for (const id of keys) forgetCache(id, [...disk.get(id)]);
    if (scope === "favorites") for (const id of keys) favorites.delete(id);
    if (scope === "recent") for (const id of keys) recent.delete(id);
    selection.clear();
    exitManagement();
    inform(`已${removalLabel(scope, keys.length)}`);
  });
  function paint() {
    const draw = { shelf: renderShelf, browse: renderBrowse, detail: renderDetail, read: renderReader, downloads: renderDownloads, settings: renderSettings };
    // 同屏按钮状态更新时保留键盘焦点；路由切换由 enterRoute 单独处理。
    const focused = main.contains(document.activeElement) ? document.activeElement : null;
    const identity = focused?.id || "";
    const action = focused?.dataset.action;
    const taskBook = focused?.dataset.book;
    const taskChapter = focused?.dataset.chapter;
    main.innerHTML = draw[route.screen] ? draw[route.screen]() : `${toolbar("找不到此页面", "#/shelf/recent")}${link("#/shelf/recent", "回到书架")}`;
    updateLayout();
    refreshManagement();
    if (main.querySelector("#reader-progress")) refreshReaderPage();
    if (identity) document.getElementById(identity)?.focus({ preventScroll: true });
    else if (action) {
      const next = [...main.querySelectorAll("[data-action]")].find(el =>
        el.dataset.action === action && el.dataset.book === taskBook && el.dataset.chapter === taskChapter);
      next?.focus({ preventScroll: true });
    }
  }
  let activeEntry;
  const scrollPositions = new Map();
  const returnLinks = new Map();
  let entryNumber = 0;
  function enterRoute(event) {
    clearTimeout(readerTimer);
    if (dialog.open) dialog.close("cancel");
    readerPress = null;
    readerAdjusting = false;
    seekPreview = null;
    seekCancelled = false;
    readerControlsOpen = !settings.autoHide;
    selection.clear();
    management.replaceChildren();
    if (!history.state?.prototypeEntry) {
      const previous = event?.oldURL ? new URL(event.oldURL).hash : "";
      history.replaceState({ prototypeEntry: `${performance.timeOrigin}-${++entryNumber}`, previous }, "");
    }
    activeEntry = history.state.prototypeEntry;
    route = parseRoute();
    if (route.screen === "read") {
      const page = Number(route.params.get("page"));
      readerPage = Number.isInteger(page) ? Math.max(1, Math.min(route.book.pages, page)) : 1;
    }
    paint();
    const titles = { shelf: "书架", browse: "浏览", downloads: "下载", settings: "设置", missing: "找不到此页面" };
    document.title = `${route.book?.title || titles[route.screen]} · 阅读原型`;
    const previousLink = returnLinks.get(activeEntry);
    const trigger = previousLink && [...shell.querySelectorAll("a[href]")].find(a => a.hash === previousLink && !a.closest("[hidden]"));
    (trigger || main).focus({ preventScroll: true });
    window.scrollTo(0, scrollPositions.get(activeEntry) || 0);
    if (main.querySelector("#reader-progress")) {
      rememberPage();
      scheduleHide();
    }
  }
  shell.addEventListener("click", event => {
    const target = event.target.closest("a, button");
    if (!target) return;
    if (target.matches("a[href]") && !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey) {
      returnLinks.set(activeEntry, target.hash);
      scrollPositions.set(activeEntry, window.scrollY);
    }
    if (target.matches("a[data-back]") && history.state?.previous && event.button === 0 &&
        !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey) {
      event.preventDefault();
      history.back();
      return;
    }
    switch (target.dataset.action) {
      case "locate-current": {
        const current = main.querySelector('.chapter-row a[aria-current="location"]');
        if (current) {
          current.focus({ preventScroll: true });
          current.scrollIntoView({ block: "center" });
        }
        break;
      }
      case "favorite": {
        const id = route.book.id;
        if (favorites.has(id)) favorites.delete(id);
        else favorites.add(id);
        paint();
        inform(favorites.has(id) ? "已加入收藏" : "已取消收藏");
        break;
      }
      case "queue": {
        const chapter = Number(target.dataset.chapter);
        const bookId = route.book.id;
        if (tasks.some(t => t.bookId === bookId && t.chapter === chapter)) break;
        // 只有用户新建任务才应用默认收藏；继续、重试、完成均只更新原任务。
        const alreadyFavorite = favorites.has(bookId);
        tasks.unshift({ bookId, chapter, status: "running", percent: 0 });
        favorites.add(bookId);
        startDownloads();
        paint();
        inform(alreadyFavorite ? "已加入样例下载任务" : "已加入下载并收藏作品");
        break;
      }
      case "task-toggle":
      case "task-cancel": {
        const i = tasks.findIndex(t => t.bookId === target.dataset.book && t.chapter === Number(target.dataset.chapter));
        if (i < 0) break;
        if (target.dataset.action === "task-cancel") tasks.splice(i, 1);
        else {
          tasks[i].status = tasks[i].status === "running" ? "paused" : "running";
          if (tasks[i].status === "running") startDownloads();
        }
        paint();
        break;
      }
      case "reader-center":
        if (event.detail === 0) setReaderControls(!readerControlsOpen);
        break;
      case "prev-page": turnPage(readerPage - 1); break;
      case "next-page": turnPage(readerPage + 1); break;
      case "select-all": {
        const boxes = [...main.querySelectorAll("[data-select]")];
        selection = boxes.every(box => box.checked) ? new Set() : new Set(boxes.map(box => box.dataset.select));
        refreshManagement();
        break;
      }
      case "remove": askRemoval(); break;
    }
  });
  main.addEventListener("submit", event => {
    if (event.target.id !== "browse-search") return;
    event.preventDefault();
    const { type, source } = browseState();
    location.hash = url("/browse", { type, source, q: main.querySelector("#browse-query").value.trim() });
  });
  shell.addEventListener("change", event => {
    const control = event.target;
    if (control.hasAttribute("data-select")) {
      if (control.checked) selection.add(control.dataset.select);
      else selection.delete(control.dataset.select);
      refreshManagement();
    }
    if (control.id === "reader-progress") {
      if (seekCancelled) displaySeek(readerPage);
      else turnPage(control.valueAsNumber);
    }
    if (control.id === "browse-source") location.hash = currentUrl({ source: control.value, tag: null });
    if (control.id === "browse-tag") location.hash = currentUrl({ tag: control.value });
    if (control.id === "auto-hide") settings.autoHide = control.checked;
    if (control.id === "chapter-order") settings.newest = control.value === "desc";
  });
  main.addEventListener("input", event => {
    if (event.target.id !== "reader-progress") return;
    if (seekCancelled) {
      displaySeek(readerPage);
      return;
    }
    seekPreview = event.target.valueAsNumber;
    displaySeek(seekPreview, true);
  });
  main.addEventListener("pointerdown", event => {
    if (route.screen !== "read") return;
    if (event.target.id === "reader-progress") seekCancelled = false;
    if (event.target.closest(".reader-top, .reader-bottom")) {
      readerAdjusting = true;
      clearTimeout(readerTimer);
      return;
    }
    if (!event.isPrimary || event.button !== 0 || !event.target.closest(".reader-stage")) {
      readerPress = null;
      return;
    }
    readerPress = { x: event.clientX, y: event.clientY, time: event.timeStamp, id: event.pointerId };
  });
  main.addEventListener("pointermove", event => {
    if (readerPress && Math.hypot(event.clientX - readerPress.x, event.clientY - readerPress.y) > 8) readerPress = null;
  });
  function interruptGesture() {
    if (seekPreview !== null) cancelSeek();
    readerPress = null;
    readerAdjusting = false;
    if (route.screen === "read") scheduleHide();
  }
  window.addEventListener("pointercancel", interruptGesture, true);
  window.addEventListener("blur", interruptGesture);
  window.addEventListener("pointerup", event => {
    const press = readerPress;
    readerPress = null;
    if (readerAdjusting) {
      readerAdjusting = false;
      scheduleHide();
    }
    const stage = event.target.closest?.(".reader-stage");
    if (!press || !stage || press.id !== event.pointerId || event.timeStamp - press.time > 500 ||
        Math.hypot(event.clientX - press.x, event.clientY - press.y) > 8) return;
    if (!event.target.closest(".reader-center") && window.getSelection()?.isCollapsed === false) return;
    // 触摸可能隐式捕获在起点元素上，按松手坐标与实际按钮边界判定。
    const center = stage.querySelector(".reader-center").getBoundingClientRect();
    if (event.clientX >= center.left && event.clientX < center.right &&
        event.clientY >= center.top && event.clientY < center.bottom) {
      setReaderControls(!readerControlsOpen);
      return;
    }
    const rect = stage.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width;
    if (x < 0.33) turnPage(readerPage - 1);
    else if (x > 0.67) turnPage(readerPage + 1);
  });
  main.addEventListener("focusout", event => {
    if (event.target.id === "reader-progress" && seekPreview !== null) cancelSeek();
    if (route.screen === "read") scheduleHide();
  });
  document.addEventListener("keydown", event => {
    if (dialog.open || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key === "Escape" && seekPreview !== null) {
      event.preventDefault();
      cancelSeek();
      return;
    }
    if (event.target.id === "reader-progress" &&
        ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(event.key)) {
      seekCancelled = false;
    }
    if (event.key === "Escape" && route.managing) {
      event.preventDefault();
      exitManagement();
    }
    if (route.screen !== "read" || !main.querySelector(".reader") || event.target.matches("input, select, textarea")) return;
    if (event.key === "Tab" && !readerControlsOpen) setReaderControls(true);
    if (event.key === "Escape" && readerControlsOpen) setReaderControls(false);
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      turnPage(readerPage + (event.key === "ArrowRight" ? 1 : -1));
    }
  });
  window.addEventListener("resize", updateLayout);
  window.addEventListener("scroll", () => { if (activeEntry) scrollPositions.set(activeEntry, window.scrollY); }, { passive: true });
  window.addEventListener("hashchange", enterRoute);
  history.scrollRestoration = "manual";
  if (!location.hash) history.replaceState(null, "", url(home));
  enterRoute();

})();
