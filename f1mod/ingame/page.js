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
        for (const at of ["18%", "42%", "66%", "90%"]) {  // the faint panel lines of the game's menu background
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
        if (data) box(head, { color: C.dark, fontSize: "1.1rem", marginLeft: "1.5rem" }, [data.team, data.date, data.era, "from " + data.slot].join("  \u00b7  "));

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
        overlay = column(document.body, { position: "absolute", left: "0", top: "0", width: "100%", height: "100%", zIndex: "99999", overflow: "hidden",
            padding: "1.5rem 2.4rem 1.2rem 2.4rem", backgroundColor: "#d5d8dd", backgroundImage: "linear-gradient(120deg, #f1f3f4 0%, #d9dce0 45%, #a5a7ab 100%)",
            fontFamily: "ParagraphFont, sans-serif", pointerEvents: "auto" });
        overlay.setAttribute("data-f1mod", "page");
        for (const name of ["click", "mousedown", "mouseup", "mousemove"]) overlay.addEventListener(name, (e) => e.stopPropagation());
        overlay.addEventListener("wheel", (e) => {  // scroll our own list, never the menu behind it
            e.stopPropagation();
            e.preventDefault();
            const list = overlay && overlay.querySelector("[data-f1mod=body]");
            if (list) list.scrollTop += e.deltaY > 0 ? 60 : -60;
            pin();
        }, { passive: false });
        button.style.display = "none";
        refresh();
    }

    function hide() {
        request++;
        if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
        overlay = null;
        button.style.display = "flex";
        pin();
    }

    // Sits in the bottom bar, just after the settings button
    function addButton() {
        if (!document.body) return;
        if (!button) {
            button = row(null, { position: "absolute", left: "50.6rem", bottom: "1.1rem", height: "2.3rem", padding: "0 0.9rem 0 0.5rem", zIndex: "99998",
                borderRadius: "0.33rem", borderBottom: "0.12rem solid " + C.edge, pointerEvents: "auto", fontFamily: "ParagraphFont, sans-serif", fontSize: "1.05rem" });
            slashes(button, "0.8rem", C.red);
            box(button, {}, "ENGINES");
            button.setAttribute("data-f1mod", "button");
            clickable(button, IDLE, LIT, show);
        }
        if (!button.parentNode || !document.body.contains(button)) document.body.appendChild(button);
    }

    addButton();
    window.addEventListener("scroll", pin, true);
    setInterval(() => { try { addButton(); pin(); } catch (e) { /* the menu is being rebuilt: try again next time */ } }, 1000);
})();
