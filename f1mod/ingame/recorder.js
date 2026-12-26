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

    // ---- the start menu's page, which our code doesn't run on yet ----

    // The career's own page comes first: if even that can't be read, the game is refusing, whatever the others are called
    const PAGES = ["TeamManagement", "FrontEnd", "FrontEndMenu", "MainMenu", "Main", "StartMenu", "StartScreen", "Start", "Title", "TitleScreen", "Menu", "Menus",
        "MainMenus", "Home", "Lobby", "Shell", "Boot", "Splash", "Launch", "Index", "Game", "UI", "Default", "Career", "CareerSetup", "NewCareer", "CareerStart",
        "CareerMode", "CreateATeam", "CreateTeam", "TeamCreator", "CreateYourTeam", "CustomTeam", "TeamCustomisation", "TeamSelect", "TeamSelection", "PreSeason",
        "SeasonStart", "PreGame", "OutGame", "NonCareer", "RaceWeekend", "Loading"];
    const MOST_SCRIPTS = 2;  // for each page: only the ones that start it, not the whole menu

    function read(file, then) {
        const x = new XMLHttpRequest();
        let finished = false;
        const done = (problem) => { if (!finished) { finished = true; then(problem ? "" : String(x.responseText || ""), problem || String(x.status)); } };
        x.onload = () => done("");
        x.onerror = () => done("error");
        try { x.open("GET", file); x.send(); } catch (e) { done(String(e)); }
        setTimeout(() => done("no answer"), 4000);
    }

    function starters(html) {
        const found = [];
        for (const tag of html.match(/<script[^>]*>/gi) || []) {
            for (const name of ["data-main", "src"]) {
                const value = (tag.match(new RegExp(name + "\\s*=\\s*[\"']([^\"']+)", "i")) || [])[1];
                if (value && !/\/lib\/|require|:\/\//i.test(value)) found.push(/\.js$/i.test(value) ? value : value + ".js");
            }
        }
        return found.slice(0, MOST_SCRIPTS);
    }

    function askForPages() {
        const queue = PAGES.map((p) => p + ".html"), answers = [];
        const next = () => {
            const file = queue.shift();
            if (!file) return send({ answers: answers });
            read(file, (text, status) => {
                answers.push(file + " | " + status + " | " + text.length);
                if (text && /^(0|200)$/.test(status)) {
                    send({ file: file, text: text.slice(0, 1200000) });
                    if (/\.html$/.test(file)) queue.unshift.apply(queue, starters(text));
                }
                next();
            });
        };
        next();
    }

    send({ parts: ["(the recorder started)"], engines: false, html: "", modules: [] });
    setTimeout(askForPages, 3000);
    setInterval(() => { try { look(); } catch (e) { /* the menu is being rebuilt: try again next time */ } }, 1000);
})();
