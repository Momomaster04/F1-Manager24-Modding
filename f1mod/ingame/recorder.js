// Notes how the game's own engine choice screens are built, so our menu can be put in their place.
// Only added by "python -m f1mod.ingame install --record". Everything goes to the panel on this PC, nowhere else.
(function () {
    "use strict";
    if (typeof window === "undefined" || window.__f1modRecorder) return;
    window.__f1modRecorder = true;

    const TO = "http://127.0.0.1:5000/ingame/screen";
    const MOST_HTML = 600000, MOST_SENT = 80;
    const MAKERS = [/ferrari/i, /mercedes/i, /honda/i, /renault/i];
    const started = Date.now();
    const seen = {};
    let sent = 0, waiting = "";

    function send(what) {
        if (sent >= MOST_SENT) return;
        sent++;
        what.page = String(window.location && window.location.href);
        what.seconds = Math.round((Date.now() - started) / 1000);
        const x = new XMLHttpRequest();
        x.open("POST", TO);
        x.setRequestHeader("Content-Type", "text/plain");
        x.send(JSON.stringify(what));
    }

    const visible = (node) => { const r = node.getBoundingClientRect(); return r.width > 0 && r.height > 0; };

    // A screen is known by its main boxes: the game calls them "Something_root"
    function parts() {
        const names = {};
        for (const node of document.querySelectorAll("[class*='_root']")) {
            if (!visible(node)) continue;
            for (const name of String(node.className).split(/\s+/)) if (/_root$/.test(name)) names[name] = true;
        }
        return Object.keys(names).sort();
    }

    // Our own page names every engine too, so it's left out
    function aboutEngines(names) {
        let html = "";
        for (const node of document.body.childNodes) if (!(node.getAttribute && node.getAttribute("data-f1mod"))) html += node.outerHTML || "";
        const makers = MAKERS.filter((m) => m.test(html)).length;
        const named = names.some((n) => /engine|supplier|powertrain|preseason/i.test(n));
        return { yes: named || (makers >= 3 && /renault|honda/i.test(html)), html: html };
    }

    // Only the names of the game's menu parts, never their contents
    function modules() {
        try { return Object.keys(window.require.s.contexts._.defined).sort(); } catch (e) { return ["not readable: " + e]; }
    }

    function look() {
        if (!document.body) return;
        const names = parts(), key = names.join(" ");
        if (key !== waiting) { waiting = key; return; }  // let it finish drawing first
        if (seen[key]) return;
        seen[key] = true;
        const engines = aboutEngines(names);
        send({ parts: names, engines: engines.yes, html: engines.yes ? engines.html.slice(0, MOST_HTML) : "", modules: engines.yes ? modules() : [] });
    }

    // The start menu is a page of its own. The installer needs that page to add our code to it, so ask the game for it.
    function askForStartPage() {
        const x = new XMLHttpRequest();
        x.onload = () => { if (x.responseText && x.status !== 404) send({ file: "FrontEnd.html", text: String(x.responseText) }); };
        x.open("GET", "FrontEnd.html");
        x.send();
    }

    // On the start menu: a small label, to show that our code runs there
    function label() {
        if (!document.body || document.querySelector("[data-f1mod=label]")) return;
        const node = document.createElement("div");
        const look = { position: "absolute", left: "1rem", bottom: "1rem", padding: "0.3rem 0.8rem", zIndex: "99999", backgroundColor: "#e8002d", color: "#f8f4f0",
            fontFamily: "ParagraphFont, sans-serif", fontSize: "1.2rem", pointerEvents: "none" };
        for (const key in look) node.style[key] = look[key];
        node.setAttribute("data-f1mod", "label");
        node.textContent = "F1MOD";
        document.body.appendChild(node);
    }
    const atStart = /frontend/i.test(String(window.location && window.location.href));

    send({ parts: ["(the recorder started)"], engines: false, html: "", modules: [] });
    if (!atStart) askForStartPage();
    setInterval(() => { try { if (atStart) label(); look(); } catch (e) { /* the menu is being rebuilt: try again next time */ } }, 1000);
})();
