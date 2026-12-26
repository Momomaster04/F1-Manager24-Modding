// The engine page shown inside the game. Runs in the game's own menu browser, so: every box is a flex box,
// sizes are in rem (18 px at 1080p) and fonts are the game's own. Colours and shapes are measured from the
// game's menus. Numbers come from the control panel.
(function () {
    "use strict";
    if (typeof window === "undefined" || window.__f1mod) return;
    window.__f1mod = true;

    const PANEL = "http://127.0.0.1:5000/ingame/engines.json";
    const WAIT = 8000;
    const C = { panel: "#1c1c29", row: "#272833", head: "#383c4b", item: "#2f3044", edge: "#4c4c65", cream: "#f8f4f0", dark: "#1d1d2a",
                dim: "#b4b5c2", red: "#e8002d", up: "#00fff7", down: "#fe4767" };
    const SECTIONS = [["Performance", 0, 3], ["Durability", 3, 5]];  // which of the stats go under which heading
    let button = null, overlay = null, request = 0, tab = "OVERVIEW";

    function box(parent, style, text) {
        const node = document.createElement("div");
        const all = Object.assign({ display: "flex", boxSizing: "border-box" }, style);
        for (const key in all) node.style[key] = all[key];
        if (text !== undefined) node.textContent = text;
        if (parent) parent.appendChild(node);
        return node;
    }
    const row = (parent, style) => box(parent, Object.assign({ flexDirection: "row", alignItems: "center" }, style));
    const column = (parent, style) => box(parent, Object.assign({ flexDirection: "column" }, style));
    const heading = (parent, text, size, colour) => box(parent, { fontFamily: "DisplayFont, sans-serif", fontWeight: "bold", fontSize: size,
        color: colour, textTransform: "uppercase", whiteSpace: "nowrap" }, text);

    // The two slanted lines in front of every title in the game
    function slashes(parent, height, colour) {
        const pair = row(parent, { marginRight: "0.7rem", marginLeft: "0.3rem", flexShrink: "0" });
        for (let i = 0; i < 2; i++) box(pair, { width: "0.25rem", height: height, marginRight: "0.3rem", backgroundColor: colour, transform: "skewX(-32deg)" });
    }

    function clickable(node, normal, hover, action) {
        const paint = (look) => { for (const key in look) node.style[key] = look[key]; };
        paint(Object.assign({ cursor: "pointer" }, normal));
        node.addEventListener("mouseenter", () => paint(hover));
        node.addEventListener("mouseleave", () => paint(normal));
        node.addEventListener("click", (e) => { e.stopPropagation(); action(); });
        return node;
    }
    const IDLE = { backgroundColor: C.item, color: C.cream }, LIT = { backgroundColor: C.cream, color: C.dark };

    const signed = (n) => (n > 0 ? "+" : "\u2212") + Math.abs(n);
    const place = (n) => n + (["th", "st", "nd", "rd"][n % 100 > 10 && n % 100 < 14 ? 0 : n % 10] || "th");

    // ---- keeping the menu still ----

    // The game's menu page is a little taller than the screen, so the mouse wheel can slide all of it. Put it back.
    function pin() {
        for (const node of [document.documentElement, document.body, document.scrollingElement]) {
            if (!node) continue;
            if (node.scrollTop) node.scrollTop = 0;
            if (node.scrollLeft) node.scrollLeft = 0;
        }
    }

    // Sizes sent along with each request, so a layout problem can be read from the panel's log
    function layout() {
        const d = document.documentElement, b = document.body;
        return [window.innerWidth, window.innerHeight, d.scrollHeight, d.clientHeight, b.scrollHeight, b.clientHeight].map(Math.round).join("-");
    }

    // ---- asking the panel ----

    function load(done) {
        const mine = ++request;
        let over = false;
        const finish = (data, problem) => {
            if (over || mine !== request) return;
            over = true;
            done(data, problem);
        };
        const off = "Couldn't reach the F1 control panel. Check that it's running, then try again.";
        setTimeout(() => finish(null, off), WAIT);
        try {
            const x = new XMLHttpRequest();
            x.onload = () => {
                let data = null;
                try { data = JSON.parse(x.responseText); } catch (e) { /* reported below */ }
                if (data && data.makers) finish(data);
                else finish(null, (data && data.error) || "The control panel's answer couldn't be read (status " + x.status + ").");
            };
            x.onerror = () => finish(null, off);
            x.open("GET", PANEL + "?t=" + Date.now() + "&layout=" + layout());
            x.send();
        } catch (e) {
            finish(null, off);
        }
    }

    // ---- the page ----

    // A dark panel like the game's. The one that is yours gets the frame the game puts round a selected panel.
    function panel(parent, framed, style) {
        const outer = column(parent, Object.assign({ borderRadius: "0.7rem", padding: "0.22rem", backgroundColor: C.panel,
            border: "0.22rem solid " + (framed ? C.cream : "rgba(28, 28, 41, 0)") }, style));
        return column(outer, { flex: "1 1 auto", borderRadius: "0.45rem", padding: "1.2rem",
            border: "0.11rem solid " + (framed ? "#898a91" : "rgba(137, 138, 145, 0.35)") });
    }

    function statRow(parent, m, s, rank) {
        const line = column(parent, { backgroundColor: C.row, marginBottom: "0.17rem", padding: "0 0.7rem", height: "3.1rem", justifyContent: "center" });
        const top = row(line, { justifyContent: "space-between" });
        box(top, { color: C.cream, fontSize: "1.15rem" }, s.label);
        const right = row(top);
        if (s.change) box(right, { color: s.change > 0 ? C.up : C.down, fontSize: "1.1rem", marginRight: "0.8rem" }, signed(s.change));
        box(right, { color: C.cream, fontSize: "1.3rem", fontWeight: "bold" }, s.value === null ? "\u2013" : s.value.toFixed(1));
        box(right, { color: C.dim, fontSize: "1.05rem", width: "2.8rem", justifyContent: "flex-end" }, rank ? place(rank) : "");
        if (s.bar !== null) {
            const track = box(line, { width: "100%", height: "0.2rem", marginTop: "0.25rem", backgroundColor: "rgba(248, 244, 240, 0.12)" });
            box(track, { width: (s.bar * 100).toFixed(1) + "%", height: "100%", backgroundColor: m.colour });
        }
    }

    function overview(parent, data) {
        const cards = row(parent, { alignItems: "stretch" });
        data.makers.forEach((m, i) => {
            const card = panel(cards, m.yours, { flex: "1 1 0", minWidth: "0", marginRight: i < data.makers.length - 1 ? "1.1rem" : "0" });
            const title = row(card);
            slashes(title, "1.1rem", m.colour);
            heading(title, m.name, "1.5rem", C.cream);
            box(card, { color: m.yours ? C.up : C.dim, fontSize: "1.05rem", margin: "0.3rem 0 0.9rem 0" }, m.yours ? "Your engine" : "Works team: " + m.works);
            for (const [name, from, to] of SECTIONS) {
                box(card, { backgroundColor: C.head, color: C.cream, fontSize: "1.05rem", height: "2.1rem", padding: "0 0.7rem", alignItems: "center",
                    marginTop: from ? "0.8rem" : "0", marginBottom: "0.17rem" }, name);
                for (let n = from; n < to; n++) {
                    const s = m.stats[n];
                    statRow(card, m, s, s.value === null ? 0 : 1 + data.makers.filter((o) => o.stats[n].value > s.value).length);
                }
            }
            box(card, { color: C.cream, fontSize: "1.05rem", textTransform: "uppercase", margin: "1.2rem 0 0.5rem 0" }, "Supplies");
            for (const team of m.supplies) {
                const line = row(card, { height: "2.2rem", backgroundColor: C.item, borderBottom: "0.11rem solid " + C.edge, borderRadius: "0.33rem", marginBottom: "0.33rem", overflow: "hidden" });
                box(line, { width: "0.33rem", height: "100%", backgroundColor: team.colour, marginRight: "0.7rem", flexShrink: "0" });
                box(line, { color: C.cream, fontSize: "1.1rem", whiteSpace: "nowrap" }, team.name);
            }
        });
        box(parent, { color: C.dark, fontSize: "1rem", marginTop: "0.9rem" },
            "Rank is among engine makers. " + (data.runs.length ? "+ and \u2212 show the last development run, " + data.runs[0].date + "." : ""));
    }

    function development(parent, data) {
        const card = panel(parent, true, {});
        const title = row(card, { marginBottom: "1rem" });
        slashes(title, "1.1rem", C.red);
        heading(title, "Recent development", "1.5rem", C.cream);
        if (!data.runs.length) {
            box(card, { color: C.cream, fontSize: "1.1rem" }, "No engine development yet. Run it from the control panel's Development page.");
            return;
        }
        const labels = data.makers[0].stats.map((s) => s.label);
        const cell = { flex: "1 1 0", minWidth: "0", marginRight: "1.5rem" };
        const top = row(card, { backgroundColor: C.head, color: C.cream, fontSize: "1.05rem", height: "2.2rem", padding: "0 0.9rem", marginBottom: "0.17rem" });
        box(top, { width: "9rem", flexShrink: "0" }, "Date");
        for (const m of data.makers) box(top, cell, m.name);
        for (const run of data.runs) {
            const line = row(card, { alignItems: "flex-start", backgroundColor: C.row, padding: "0.7rem 0.9rem", marginBottom: "0.17rem", color: C.cream, fontSize: "1.05rem" });
            box(line, { width: "9rem", flexShrink: "0" }, run.date);
            for (const changes of run.makers) {
                const list = column(line, cell), shown = labels.filter((k) => changes[k]);
                if (!shown.length) box(list, { color: C.dim }, "No change");
                for (const k of shown) {
                    const entry = row(list, { justifyContent: "space-between", marginBottom: "0.2rem" });
                    box(entry, {}, k);
                    box(entry, { color: changes[k] > 0 ? C.up : C.down }, signed(changes[k]));
                }
            }
        }
    }

    function draw(data, problem) {
        while (overlay.firstChild) overlay.removeChild(overlay.firstChild);
        if (!backdrop) for (const at of ["18%", "42%", "66%", "90%"]) {  // the faint panel lines of the game's menu background
            box(overlay, { position: "absolute", left: at, top: "0", width: "0.06rem", height: "100%", backgroundColor: "rgba(29, 29, 42, 0.10)" });
            box(overlay, { position: "absolute", left: "0", top: at, width: "100%", height: "0.06rem", backgroundColor: "rgba(29, 29, 42, 0.10)" });
        }
        const head = row(overlay, { height: "3rem", flexShrink: "0", position: "relative" });
        const back = clickable(box(head, { width: "2.9rem", height: "2.9rem", borderRadius: "0.33rem", alignItems: "center", justifyContent: "center",
            borderBottom: "0.12rem solid " + C.edge, marginRight: "0.8rem" }), { backgroundColor: C.item }, { backgroundColor: "#4a4c68" }, hide);
        back.setAttribute("data-f1mod", "close");
        const arrow = box(back, { position: "relative", width: "1.2rem", height: "1.2rem", alignItems: "center" });
        box(arrow, { width: "1.2rem", height: "0.2rem", backgroundColor: C.cream });
        box(arrow, { position: "absolute", left: "0.12rem", top: "0.25rem", width: "0.7rem", height: "0.7rem", transform: "rotate(45deg)",
            borderLeft: "0.2rem solid " + C.cream, borderBottom: "0.2rem solid " + C.cream });
        slashes(head, "1.5rem", C.red);
        heading(head, "Engines", "2rem", C.dark);
        if (data) box(head, { color: C.dark, fontSize: "1.1rem", marginLeft: "1.5rem" }, [data.team, data.date, "Era: " + data.era, "from " + data.slot].join("  \u00b7  "));

        const tabs = row(overlay, { height: "2.3rem", margin: "1.3rem 0 0.6rem 0", flexShrink: "0", position: "relative" });
        for (const name of ["OVERVIEW", "DEVELOPMENT"]) {
            const node = box(tabs, { height: "100%", padding: "0 1.1rem", marginRight: "0.3rem", alignItems: "center", borderRadius: "0.22rem", fontSize: "1.1rem" }, name);
            node.setAttribute("data-f1mod", name.toLowerCase());
            clickable(node, name === tab ? LIT : IDLE, name === tab ? LIT : { backgroundColor: "#4a4c68", color: C.cream }, () => { tab = name; if (data) draw(data); });
        }
        const body = column(overlay, { flex: "1 1 0", minHeight: "0", overflowY: "auto", position: "relative" });
        body.setAttribute("data-f1mod", "body");
        if (data) return tab === "OVERVIEW" ? overview(body, data) : development(body, data);
        const note = panel(body, true, { width: "46rem" });
        box(note, { color: C.cream, fontSize: "1.2rem" }, problem || "Loading\u2026");
        if (problem) clickable(box(note, { alignSelf: "flex-start", marginTop: "1.2rem", padding: "0.6rem 1.6rem", borderRadius: "0.33rem", fontSize: "1.1rem" }, "Try again"),
            LIT, { backgroundColor: "#ffffff", color: C.dark }, refresh);
    }

    function refresh() {
        draw(null);
        load((data, problem) => { if (overlay) draw(data, problem); });
    }

    function show() {
        if (overlay) return;
        pin();
        const bar = barShown();  // leave the game's own bar in view under the page, as its other screens do
        overlay = column(document.body, Object.assign({ position: "absolute", left: "0", top: "0", width: "100%", height: bar ? Math.round(bar.top - 6) + "px" : "100%",
            zIndex: "99999", overflow: "hidden", padding: "1.5rem 2.4rem 0.6rem 2.4rem", fontFamily: "ParagraphFont, sans-serif", pointerEvents: "auto" },
            bar && openScene() ? {} : { backgroundColor: "#d5d8dd", backgroundImage: "linear-gradient(120deg, #f1f3f4 0%, #d9dce0 45%, #a5a7ab 100%)" }));
        overlay.setAttribute("data-f1mod", "page");
        for (const name of ["click", "mousedown", "mouseup", "mousemove"]) overlay.addEventListener(name, (e) => e.stopPropagation());
        overlay.addEventListener("wheel", (e) => {  // scroll our own list, never the menu behind it
            e.stopPropagation();
            e.preventDefault();
            const list = overlay && overlay.querySelector("[data-f1mod=body]");
            if (list) list.scrollTop += e.deltaY > 0 ? 60 : -60;
            pin();
        }, { passive: false });
        updateButtons();
        refresh();
    }

    function hide() {
        request++;
        if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
        overlay = null;
        closeScene();
        updateButtons();
        pin();
    }

    // ---- the game's moving background ----

    // The game draws its menus as layers over a live 3D scene. To show that scene behind our page, as the game's own
    // screens do, the panels of the screen underneath are hidden and a see-through light sheet goes under the bar.
    let backdrop = null, watching = 0, hidden = [], unlit = [], sceneReported = false;

    const fullScreen = (node) => { const r = rect(node); return r.width >= window.innerWidth * 0.9 && r.height >= window.innerHeight * 0.9; };

    // The full-screen layer that holds the bar
    function barLayer() {
        let node = navBar;
        while (node && node !== document.body && !fullScreen(node)) node = node.parentNode;
        return node && node !== document.body ? node : null;
    }

    // The strip behind the bar, with the date and the money, is a layer of its own and stays
    const isStrip = (node) => /(^|\s)MainNavigationBar_root(\s|$)/.test(String(node.className || ""));

    // Full-screen boxes with no words in them are the game's background, so they stay
    function hidePanels(node, kept) {
        if (node === backdrop || node === overlay || node === button || isStrip(node) || hidden.some((h) => h[0] === node)) return;
        const words = /\S/.test(node.textContent || "");
        if (fullScreen(node) || node.querySelector(".MainNavigationBar_root")) {
            if (words) for (const child of kids(node)) hidePanels(child, kept);
            else kept.push(node);
            return;
        }
        hidden.push([node, node.style.opacity, node.style.visibility]);
        node.style.opacity = "0";
        node.style.visibility = "hidden";
    }

    // The game groups its layers, so look beside the bar's layer and beside every group it sits in
    function hideScreen(layer) {
        const kept = [];
        for (let node = layer; node && node !== document.body; node = node.parentNode) {
            for (const other of kids(node.parentNode)) if (other !== node && !/^(SCRIPT|STYLE|LINK)$/.test(other.tagName)) hidePanels(other, kept);
        }
        return kept;
    }

    // The light sheet goes just under the strip, or under the bar if there is no strip
    function sheetGoesBefore(layer) {
        let node = document.querySelector(".MainNavigationBar_root");
        while (node && node.parentNode && node.parentNode !== document.body && !fullScreen(node.parentNode)) node = node.parentNode;
        return node && node.parentNode ? node : layer;
    }

    // Only one tab should look chosen, so the game's own one is unlit while our page is open
    function unlight(node) {
        const was = String(node.className || "");
        if (/(^|\s)toggled(\s|$)/.test(was)) {
            const now = was.replace(/(^|\s)toggled(?=\s|$)/g, "$1untoggled");
            unlit.push([node, was, now]);
            node.className = now;
        }
        for (const child of kids(node)) unlight(child);
    }

    function openScene() {
        const layer = barLayer();
        if (!layer) return false;
        const above = sheetGoesBefore(layer);
        backdrop = box(null, { position: "absolute", left: "0", top: "0", width: "100%", height: "100%", pointerEvents: "none", zIndex: getComputedStyle(above).zIndex || "auto",
            backgroundImage: "linear-gradient(105deg, rgba(241, 243, 244, 0.9) 0%, rgba(228, 230, 233, 0.78) 45%, rgba(200, 203, 208, 0.3) 100%)" });
        backdrop.setAttribute("data-f1mod", "backdrop");
        above.parentNode.insertBefore(backdrop, above);
        const kept = hideScreen(layer);
        unlight(navBar);
        watching = setInterval(() => { try { hideScreen(layer); } catch (e) { /* the game is changing screen */ } }, 200);  // a screen that appears later
        if (!sceneReported) {
            sceneReported = true;
            const names = (nodes) => nodes.slice(0, 40).map((n) => n.className + " | " + place4(rect(n)));
            send({ kept: names(kept), hidden: names(hidden.map((h) => h[0])), groups: names(kids(document.body)), sheetBefore: names([above]) });
        }
        return true;
    }

    function closeScene() {
        clearInterval(watching);
        for (const [node, opacity, visibility] of hidden) { node.style.opacity = opacity; node.style.visibility = visibility; }
        for (const [node, was, now] of unlit) if (node.className === now) node.className = was;
        if (backdrop && backdrop.parentNode) backdrop.parentNode.removeChild(backdrop);
        hidden = [];
        unlit = [];
        backdrop = null;
    }

    // ---- the tab in the game's bottom bar ----

    const inPage = (node) => !!(node && document.body.contains(node));
    const rect = (node) => node.getBoundingClientRect();
    const kids = (node) => Array.prototype.filter.call(node.childNodes, (n) => n.nodeType === 1 && n !== navTab);
    const place4 = (r) => [r.left, r.top, r.width, r.height].map(Math.round).join(",");
    const seen = (r) => r.width > 0 && r.height > 0;
    let navTab = null, navBar = null, settled = false, failures = 0, everFound = false, problem = "no bar found", ticks = 0, reported = false;

    function barShown() {
        if (!settled || !inPage(navTab)) return null;
        const r = rect(navTab);
        return seen(r) && r.top > window.innerHeight * 0.8 && r.top < window.innerHeight ? r : null;
    }

    // The bar is the row of eight or more equal boxes at the bottom of the screen
    function findBar() {
        let best = null, most = 7;
        for (const node of document.querySelectorAll("div")) {
            const count = node.childNodes.length;
            if (count <= most || count > 40) continue;
            const r = rect(node);
            if (!seen(r) || r.top < window.innerHeight * 0.85 || r.height > window.innerHeight * 0.12) continue;
            const boxes = kids(node).map(rect).filter(seen);
            if (boxes.length <= most) continue;
            const wide = boxes.map((b) => b.width), top = boxes[0].top;
            if (Math.max.apply(null, wide) > 1.4 * Math.min.apply(null, wide) || boxes.some((b) => Math.abs(b.top - top) > 3)) continue;
            best = node;
            most = boxes.length;
        }
        return best;
    }

    // An engine drawn from small boxes, so it needs no picture file
    function engineIcon(parent) {
        const icon = box(parent, { position: "relative", width: "1.5rem", height: "1.3rem" });
        const parts = [[0.27, 0.42, 0.92, 0.76], [0.45, 0.06, 0.6, 0.18], [0.67, 0.2, 0.16, 0.24], [0, 0.5, 0.15, 0.6], [0.12, 0.72, 0.2, 0.16], [1.16, 0.56, 0.34, 0.5]];
        const drawn = parts.map((p) => box(icon, { position: "absolute", left: p[0] + "rem", top: p[1] + "rem", width: p[2] + "rem", height: p[3] + "rem", borderRadius: "0.05rem" }));
        return (colour) => { for (const part of drawn) part.style.backgroundColor = colour; };
    }

    function addTab() {
        if (inPage(navTab) || failures >= 5) return;
        navTab = null;
        const bar = findBar();
        if (!bar) return;
        const shown = kids(bar).filter((n) => seen(rect(n))), last = shown[shown.length - 1], size = rect(last);
        const gap = rect(shown[1]).left - rect(shown[0]).right;
        // The same kind of box as its neighbour, so the game's own styles space it, but never copying a lit-up look
        const node = last.cloneNode(false);
        node.removeAttribute("id");
        node.className = String(last.className || "").split(/\s+/).filter((c) => !/^first$|active|select|focus|toggled|hover|disabled|locked|down|notification/i.test(c)).concat("untoggled").join(" ");
        const look = { display: "flex", boxSizing: "border-box", position: "relative", flex: "0 0 auto", alignSelf: "stretch", width: size.width + "px", alignItems: "center",
            justifyContent: "center", cursor: "pointer", pointerEvents: "auto", visibility: "hidden" };
        for (const key in look) node.style[key] = look[key];
        node.setAttribute("data-f1mod", "tab");
        const paintIcon = engineIcon(node);
        const label = box(node, { position: "absolute", left: "50%", bottom: "110%", marginLeft: "-3rem", width: "6rem", height: "1.9rem", alignItems: "center", justifyContent: "center",
            backgroundColor: C.panel, color: C.cream, fontFamily: "ParagraphFont, sans-serif", fontSize: "1rem", borderRadius: "0.33rem", pointerEvents: "none" }, "Engines");
        let over = false;
        node.f1modPaint = () => {
            node.style.backgroundColor = overlay ? C.cream : over ? "rgba(248, 244, 240, 0.18)" : "rgba(0, 0, 0, 0)";
            paintIcon(overlay ? C.dark : C.cream);
            label.style.display = over && !overlay ? "flex" : "none";
        };
        node.addEventListener("mouseenter", () => { over = true; node.f1modPaint(); });
        node.addEventListener("mouseleave", () => { over = false; node.f1modPaint(); });
        node.addEventListener("click", (e) => { e.stopPropagation(); if (overlay) hide(); else show(); });
        node.f1modPaint();
        bar.insertBefore(node, last.nextSibling);
        navTab = node;
        navBar = bar;
        settled = false;
        settle(node, bar, last, gap, size.width + gap, [], 0);
    }

    // The game only works out where a new box goes when it next draws, so a box measured straight away has no size.
    // The tab stays hidden while this waits for that, evens the gap, and widens whatever is too narrow to hold it.
    function settle(node, bar, last, gap, step, widened, tries) {
        setTimeout(() => {
            if (navTab !== node || !inPage(node)) return;  // the game rebuilt its bar: the next tick starts again
            const again = () => settle(node, bar, last, gap, step, widened, tries + 1);
            const r = rect(node), n = rect(last);
            const inRow = seen(r) && seen(n) && Math.abs(r.top - n.top) < 4 && r.left >= n.right - 3;
            if (tries < 20) {
                if (!inRow) return again();
                if (!node.style.marginLeft && Math.abs(r.left - n.right - gap) > 0.5) {
                    node.style.marginLeft = gap - (r.left - n.right) + "px";
                    return again();
                }
                for (let up = bar; up && up !== document.body && rect(up).width < window.innerWidth * 0.9; up = up.parentNode) {
                    if (r.right <= rect(up).right + 1 || widened.some((w) => w[0] === up)) continue;
                    widened.push([up, up.style.width]);
                    up.style.width = rect(up).width + step + "px";
                    return again();
                }
            }
            if (inRow && r.right <= window.innerWidth) {
                node.style.visibility = "visible";
                settled = everFound = true;
                problem = "";
                failures = 0;
                last.style.borderTopRightRadius = last.style.borderBottomRightRadius = "0";  // it's no longer the end of the bar
                matchHeight(node, last);
            } else {
                problem = "the tab didn't fit: " + [r, n, rect(bar)].map(place4).join(" / ");
                for (const [up, width] of widened) up.style.width = width;
                bar.removeChild(node);
                navTab = navBar = null;
                failures++;
            }
            updateButtons();
        }, 100);
    }

    // The game's tabs grow while the mouse is on the bar. Ours should grow with them from the game's own styles; if it
    // is still a different height after a moment, copy its neighbour's.
    function matchHeight(node, neighbour) {
        let wrong = 0;
        const timer = setInterval(() => {
            if (!inPage(node)) return clearInterval(timer);
            const want = rect(neighbour).height;
            if (!want || Math.abs(rect(node).height - want) <= 1) { if (wrong < 4) wrong = 0; return; }
            if (++wrong >= 4) node.style.height = want + "px";
        }, 50);
    }

    // Used only if the bar can't be found
    function addButton() {
        if (!button) {
            button = row(null, { position: "absolute", left: "50.6rem", bottom: "1.1rem", height: "2.3rem", padding: "0 0.9rem 0 0.5rem", zIndex: "99998",
                borderRadius: "0.33rem", borderBottom: "0.12rem solid " + C.edge, pointerEvents: "auto", fontFamily: "ParagraphFont, sans-serif", fontSize: "1.05rem" });
            slashes(button, "0.8rem", C.red);
            box(button, {}, "ENGINES");
            button.setAttribute("data-f1mod", "button");
            clickable(button, IDLE, LIT, show);
        }
        if (!inPage(button)) document.body.appendChild(button);
    }

    function updateButtons() {
        if (button) button.style.display = overlay || everFound ? "none" : "flex";
        if (navTab) navTab.f1modPaint();
    }

    // How the bar is built, sent once to the panel, so a problem can be fixed without guessing
    function report() {
        reported = true;
        const about = (node) => [node.tagName, String(node.className), place4(rect(node))].join(" | ");
        const above = [];
        for (let node = navBar; node && node !== document.documentElement && above.length < 12; node = node.parentNode) above.push(about(node));
        const low = [];
        for (const node of document.querySelectorAll("div")) {
            const r = rect(node);
            if (low.length < 150 && seen(r) && r.top > window.innerHeight * 0.88 && r.height < window.innerHeight * 0.12) low.push(node.childNodes.length + " | " + about(node));
        }
        send({ found: everFound, problem: problem, layout: layout(), above: above, low: low, html: navBar ? String(navBar.outerHTML).slice(0, 30000) : "" });
    }

    function send(what) {
        const x = new XMLHttpRequest();
        x.open("POST", PANEL.replace("engines.json", "report"));
        x.setRequestHeader("Content-Type", "text/plain");
        x.send(JSON.stringify(what));
    }

    function tick() {
        if (!document.body) return;
        ticks++;
        pin();
        addTab();
        if (!everFound && ticks > 15) addButton();
        updateButtons();
        if (!reported && (settled || ticks > 20)) report();
    }

    // Choosing another tab in the game's bar closes our page
    document.addEventListener("click", (e) => {
        if (overlay && navBar && navBar.contains(e.target) && !navTab.contains(e.target)) hide();
    }, true);
    window.addEventListener("scroll", pin, true);
    setInterval(() => { try { tick(); } catch (e) { problem = String(e); /* the menu is being rebuilt: try again next time */ } }, 1000);
})();
