// This document has its own origin and contains only the current publication.
(() => {
    const body = document.querySelector("main");
    const style = document.getElementById("book-style");
    const links = root => Array.from(root.querySelectorAll("a[data-document]"));
    let current = "";
    let restore = null;
    function release() { restore = null; }
    for (const event of ["pointerdown", "keydown", "wheel", "touchstart"])
        window.addEventListener(event, release, {capture: true, passive: true});
    body.addEventListener("load", () => { if (restore) restore(); }, true);
    let sentences = new Map();
    let highlighted = null;
    function clearCues() {
        if (highlighted) highlighted.removeAttribute("data-narration-current");
        highlighted = null;
        for (const node of sentences.keys()) {
            if (node.hasAttribute("data-narration-focus")) {
                node.removeAttribute("tabindex");
                node.removeAttribute("data-narration-focus");
            }
        }
        sentences = new Map();
    }
    window.bindNarration = (doc, anchors) => {
        if (doc !== current) return false;
        clearCues();
        for (const anchor of anchors) {
            const node = anchor ? document.getElementById(anchor) : body;
            if (!node || !body.contains(node)) { clearCues(); return false; }
            sentences.set(node, anchor);
            if (!node.hasAttribute("tabindex") && !node.matches("a[href]")) {
                node.tabIndex = 0;
                node.setAttribute("data-narration-focus", "");
            }
        }
        return true;
    };
    window.markNarration = (doc, anchor) => {
        if (doc !== current) return;
        const node = anchor ? document.getElementById(anchor) : body;
        if (!sentences.has(node)) return;
        if (highlighted) highlighted.removeAttribute("data-narration-current");
        highlighted = node;
        node.setAttribute("data-narration-current", "");
        const rect = node.getBoundingClientRect();
        if (node !== body && (rect.bottom <= 0 || rect.top >= innerHeight)) {
            release();
            node.scrollIntoView({block: "center"});
        }
    };
    function seekSentence(event) {
        for (let node = event.target; node && body.contains(node); node = node.parentElement) {
            if (!sentences.has(node)) continue;
            event.preventDefault();
            const route = new URL("/narrate", location.origin);
            route.search = new URLSearchParams({from: current, anchor: sentences.get(node)});
            location.assign(route.href);
            return;
        }
    }
    body.addEventListener("keydown", event => {
        if ((event.key === "Enter" || event.key === " ") && !event.repeat && !event.target.closest("a")) seekSentence(event);
    });
    body.addEventListener("click", event => {
        const link = event.target.closest("a");
        if (!link) { seekSentence(event); return; }
        event.preventDefault();
        if (!link.dataset.document) { seekSentence(event); return; }
        const route = new URL("/follow", location.origin);
        route.search = new URLSearchParams({
            from: current, document: link.dataset.document, anchor: link.dataset.anchor || "",
            kind: link.dataset.kind || "link", slot: links(body).indexOf(link),
            top: Math.round(link.getBoundingClientRect().top), left: Math.round(link.getBoundingClientRect().left)
        });
        location.assign(route.href);
    });

    window.openPublication = (page, ref) => {
        const template = document.createElement("template");
        template.innerHTML = page.html;
        const fragment = template.content;
        const target = page.anchor ? fragment.getElementById(page.anchor) : null;
        const link = ref ? links(fragment)[ref.slot] : null;
        if (page.anchor && !target) return false;
        if (ref && (!link || link.dataset.document !== ref.document ||
                    (link.dataset.anchor || "") !== ref.anchor)) return false;

        clearCues();
        body.replaceChildren(fragment);
        style.textContent = page.css;
        current = page.document;
        document.title = page.title;
        const spot = link || target;
        if (spot) {
            const ancestors = [];
            for (let el = spot; el && el !== body; el = el.parentElement) ancestors.push(el);
            for (const el of ancestors.reverse()) {
                el.hidden = false;
                if (getComputedStyle(el).display === "none") el.style.setProperty("display", "revert", "important");
                if (["hidden", "collapse"].includes(getComputedStyle(el).visibility))
                    el.style.setProperty("visibility", "visible", "important");
            }
            if (!spot.hasAttribute("tabindex") && !spot.matches("a[href]")) spot.tabIndex = -1;
            spot.focus({preventScroll: true});
        }
        function align() {
            if (link) {
                const rect = link.getBoundingClientRect();
                scrollBy(rect.left - Math.min(ref.left, innerWidth - 1), rect.top - Math.min(ref.top, innerHeight - 1));
            }
            else if (target) target.scrollIntoView({block: "start"});
            else scrollTo(0, 0);
        }
        restore = spot ? align : null;
        align();
        requestAnimationFrame(() => { if (restore === align) align(); });
        return true;
    };
})();
