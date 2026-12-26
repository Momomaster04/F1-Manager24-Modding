// The engine page shown inside the game. Runs in the game's own menu browser, so: every box is a flex box,
// sizes are in rem (18 px at 1080p) and fonts are the game's own. Numbers come from the control panel.
(function () {
    "use strict";
    if (typeof window === "undefined" || window.__f1mod) return;
    window.__f1mod = true;

    const PANEL = "http://127.0.0.1:5000/ingame/engines.json";
    const WAIT = 8000;
    const C = { back: "rgba(10, 10, 16, 0.97)", panel: "#1b1b26", row: "#2b2c3c", text: "#f5f3f0", dim: "#a9a9b8",
                red: "#e8112d", up: "#1fe0d0", down: "#ff5a6e" };
    let button = null, overlay = null, request = 0;

    function box(parent, style, text) {
        const node = document.createElement("div");
        const all = Object.assign({ display: "flex", boxSizing: "border-box" }, style);
        for (const key in all) node.style[key] = all[key];
        if (text !== undefined) node.textContent = text;
        if (parent) parent.appendChild(node);
        return node;
    }

    function clickable(node, normal, hover, action) {
        node.style.cursor = "pointer";
        node.style.backgroundColor = normal;
        node.addEventListener("mouseenter", () => { node.style.backgroundColor = hover; });
        node.addEventListener("mouseleave", () => { node.style.backgroundColor = normal; });
        node.addEventListener("click", (e) => { e.stopPropagation(); action(); });
        return node;
    }

    const signed = (n) => (n > 0 ? "+" : "\u2212") + Math.abs(n);
    const title = (parent, text, size) => box(parent, { fontFamily: "DisplayFont, sans-serif", fontSize: size, color: C.text }, text);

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
            x.open("GET", PANEL + "?t=" + Date.now());
            x.send();
        } catch (e) {
            finish(null, off);
        }
    }

    function makerCard(parent, m, last) {
        const card = box(parent, { flexDirection: "column", flex: "1 1 0", minWidth: "0", marginRight: last ? "0" : "1rem", padding: "1.1rem",
            backgroundColor: C.panel, borderTop: "0.25rem solid " + m.colour });
        const head = box(card, { flexDirection: "row", justifyContent: "space-between", alignItems: "center" });
        title(head, m.name.toUpperCase(), "1.5rem");
        if (m.yours) box(head, { padding: "0.15rem 0.6rem", backgroundColor: C.text, color: "#14141c", fontSize: "0.85rem" }, "YOUR ENGINE");
        for (const s of m.stats) {
            const row = box(card, { flexDirection: "column", marginTop: "0.7rem", padding: "0.7rem 0.8rem", backgroundColor: C.row });
            const line = box(row, { flexDirection: "row", justifyContent: "space-between", alignItems: "center" });
            box(line, { color: C.dim, fontSize: "1.1rem" }, s.label);
            const right = box(line, { flexDirection: "row", alignItems: "center" });
            if (s.change) box(right, { color: s.change > 0 ? C.up : C.down, fontSize: "1.1rem", marginRight: "0.7rem" }, signed(s.change));
            box(right, { color: C.text, fontSize: "1.35rem" }, s.value === null ? "\u2013" : String(s.value));
            if (s.bar !== null) {
                const track = box(row, { width: "100%", height: "0.25rem", marginTop: "0.35rem", backgroundColor: "rgba(255, 255, 255, 0.12)" });
                box(track, { width: (s.bar * 100).toFixed(1) + "%", height: "100%", backgroundColor: m.colour });
            }
        }
        box(card, { color: C.dim, fontSize: "0.9rem", marginTop: "0.9rem" }, "SUPPLIES");
        box(card, { color: C.text, fontSize: "1.1rem", marginTop: "0.3rem", flexWrap: "wrap" }, [m.works].concat(m.customers).join(", "));
    }

    function history(parent, data) {
        title(parent, "RECENT DEVELOPMENT", "1.3rem").style.margin = "1.8rem 0 0.7rem 0";
        if (!data.runs.length) {
            box(parent, { color: C.dim, fontSize: "1rem" }, "No engine development yet. Run it from the control panel's Development page.");
            return;
        }
        const cells = (date, texts, colour) => {
            const row = box(parent, { flexDirection: "row", marginBottom: "0.3rem", padding: "0.7rem 0.9rem", backgroundColor: C.panel, fontSize: "1.1rem" });
            box(row, { width: "9rem", flexShrink: "0", color: C.text }, date);
            for (const t of texts) box(row, { flex: "1 1 0", minWidth: "0", paddingRight: "0.8rem", color: colour || (t ? C.text : C.dim) }, t || "No change");
        };
        const labels = data.makers[0].stats.map((s) => s.label);
        cells("", data.makers.map((m) => m.name), C.dim);
        for (const run of data.runs) cells(run.date, run.makers.map((c) => labels.filter((k) => c[k]).map((k) => k + " " + signed(c[k])).join(", ")));
    }

    function draw() {
        while (overlay.firstChild) overlay.removeChild(overlay.firstChild);
        const head = box(overlay, { flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: "1.2rem", flexShrink: "0" });
        const left = box(head, { flexDirection: "row", alignItems: "center" });
        box(left, { width: "0.4rem", height: "2rem", backgroundColor: C.red, marginRight: "0.9rem" });
        title(left, "ENGINES", "2rem");
        const info = box(left, { color: C.dim, fontSize: "1.1rem", marginLeft: "1.4rem" }, "Loading\u2026");
        const close = clickable(box(head, { padding: "0.6rem 1.6rem", color: "#14141c", fontSize: "1.1rem" }, "Close"), C.text, "#ffffff", hide);
        close.setAttribute("data-f1mod", "close");
        const body = box(overlay, { flexDirection: "column", flex: "1 1 0", minHeight: "0", overflowY: "auto" });
        load((data, problem) => {
            if (!overlay) return;
            if (problem) {
                info.textContent = "";
                box(body, { color: C.text, fontSize: "1.3rem", margin: "2rem 0 1.2rem 0" }, problem);
                const again = box(body, { alignSelf: "flex-start", padding: "0.6rem 1.6rem", color: C.text, fontSize: "1.1rem" }, "Try again");
                clickable(again, C.row, "#3d3f55", draw);
                return;
            }
            info.textContent = [data.team, data.date, data.era, "from " + data.slot].join("  \u00b7  ");
            const cards = box(body, { flexDirection: "row", flexShrink: "0" });
            data.makers.forEach((m, i) => makerCard(cards, m, i === data.makers.length - 1));
            history(body, data);
        });
    }

    function show() {
        if (overlay) return;
        overlay = box(document.body, { position: "absolute", left: "0", top: "0", width: "100%", height: "100%", zIndex: "99999", flexDirection: "column",
            padding: "2.4rem 3rem", backgroundColor: C.back, fontFamily: "ParagraphFont, sans-serif", pointerEvents: "auto" });
        overlay.setAttribute("data-f1mod", "page");
        button.style.display = "none";
        for (const name of ["click", "mousedown", "mouseup", "mousemove", "wheel"]) overlay.addEventListener(name, (e) => e.stopPropagation());
        draw();
    }

    function hide() {
        request++;
        if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
        overlay = null;
        button.style.display = "flex";
    }

    function addButton() {
        if (!document.body) return;
        if (!button) {
            button = box(null, { position: "absolute", left: "50%", top: "0", marginLeft: "-4rem", width: "8rem", height: "2rem", zIndex: "99998",
                alignItems: "center", justifyContent: "center", color: C.text, fontFamily: "DisplayFont, sans-serif", fontSize: "1rem",
                borderBottom: "0.15rem solid " + C.red, pointerEvents: "auto" }, "ENGINES");
            button.setAttribute("data-f1mod", "button");
            clickable(button, "rgba(27, 27, 38, 0.92)", "#3d3f55", show);
        }
        if (!button.parentNode || !document.body.contains(button)) document.body.appendChild(button);
    }

    addButton();
    setInterval(() => { try { addButton(); } catch (e) { /* the menu is being rebuilt: try again next time */ } }, 1000);
})();
