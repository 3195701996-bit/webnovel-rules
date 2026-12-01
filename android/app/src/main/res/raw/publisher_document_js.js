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
    body.addEventListener("click", event => {
        const link = event.target.closest("a");
        if (!link) return;
        event.preventDefault();
        if (!link.dataset.document) return;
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
