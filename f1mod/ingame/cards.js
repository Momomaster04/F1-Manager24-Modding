// Two cards on the game's own engine supplier screen: "Create your own" and "Partner". They sit next to the game's
// supplier cards, never inside them, so the game can redraw its screen as it likes. Names and prices come from the
// control panel, and are asked for again every few seconds so a change there shows up here.
(function () {
    "use strict";
    if (typeof window === "undefined" || window.__f1modCards) return;
    window.__f1modCards = true;

    const PANEL = "http://127.0.0.1:5000/ingame/supplier";
    const START = /frontend/i.test(String(window.location && window.location.href));  // the start menu is a page of its own
    const LOOK_EVERY = 300, ASK_EVERY = 3000, WAIT = 8000;
    const CREAM = "#f8f4f0", DIM = "#a9adbb", RED = "#e8002d", DARK = "#1c1c29", CYAN = "#00fff7";
    const TINTS = { alone: "#7a1fa0", partner: "#0f6e8c" };
    let holder = null, data = null, problem = "", place = "", asked = 0, latest = 0, asking = false, open = false, over = "", drawn = "";
    let supplier = "", since = 0;  // the supplier picked on the game's own cards, and when we first saw it
    let pressed = 0;  // when the mouse button went down, while it's still down

    function box(parent, style, text) {
        const node = document.createElement("div");
        const all = Object.assign({ display: "flex", boxSizing: "border-box" }, style);
        for (const key in all) node.style[key] = all[key];
        if (text !== undefined) node.textContent = text;
        if (parent) parent.appendChild(node);
        return node;
    }
    const words = (parent, text, style) => box(parent, Object.assign({ color: CREAM, fontSize: "1.05rem", whiteSpace: "nowrap" }, style), text);
    const title = (parent, text, style) => words(parent, text, Object.assign({ fontFamily: "DisplayFont, sans-serif", fontWeight: "bold", textTransform: "uppercase" }, style));
    const money = (n) => "$" + (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
    const rect = (node) => node.getBoundingClientRect();
    const seen = (r) => r.width > 0 && r.height > 0;

    // ---- asking the panel ----

    function ask(choice) {
        const mine = ++latest;
        asked = Date.now();
        asking = true;
        const finish = (reply, trouble) => {
            if (mine !== latest || !asking) return;
            asking = false;
            if (reply) { data = reply; problem = reply.problem || ""; } else problem = trouble;
            draw();
        };
        const off = "Couldn't reach the F1 control panel. Check that it's running.";
        setTimeout(() => finish(null, off), WAIT);
        const x = new XMLHttpRequest();
        x.onload = () => {
            let reply = null;
            try { reply = JSON.parse(x.responseText); } catch (e) { /* said below */ }
            if (reply && reply.costs) finish(reply); else finish(null, (reply && reply.error) || off);
        };
        x.onerror = () => finish(null, off);
        if (choice) {
            x.open("POST", PANEL);
            x.setRequestHeader("Content-Type", "text/plain");
            x.send(JSON.stringify(Object.assign({ page: START ? "start" : "career" }, choice)));
        } else {
            x.open("GET", PANEL + ".json?page=" + (START ? "start" : "career") + "&t=" + asked);
            x.send();
        }
    }

    // ---- where the cards go ----

    // The space between the game's cards and its attribute bars, in line with the two rows of cards
    function measure() {
        const screen = document.querySelector(".EngineChoice_root");
        if (!screen || !seen(rect(screen))) return null;
        const rows = Array.prototype.filter.call(screen.querySelectorAll(".EngineChoice_supplierRow"), (r) => seen(rect(r)));
        const stats = screen.querySelector(".EngineChoice_statsTable");
        if (rows.length < 2 || !stats) return null;
        const cards = [];
        for (const row of rows) for (const card of row.querySelectorAll(".SupplierButton_root")) cards.push(rect(card));
        if (cards.length < 2) return null;
        const right = Math.max.apply(null, cards.map((r) => r.right)), end = rect(stats).left;
        const inRow = cards.filter((r) => Math.abs(r.top - cards[0].top) < r.height / 2).sort((a, b) => a.left - b.left);
        const gap = inRow.length > 1 ? Math.max(8, inRow[1].left - inRow[0].right) : 28;
        const width = Math.min(cards[0].width, end - right - 2 * gap);
        const last = rect(rows[rows.length - 1].querySelector(".SupplierButton_root") || rows[rows.length - 1]);
        if (width < 150) return null;
        // Something drawn over the game's screen, like its settings, should cover our cards too
        if (document.elementFromPoint) {
            const front = document.elementFromPoint(cards[0].left + cards[0].width / 2, cards[0].top + cards[0].height / 2);
            if (front && front !== document.body && front !== document.documentElement && !screen.contains(front)) return null;
        }
        // The supplier that's picked on the game's own cards, and whose attributes are on the right
        const picked = screen.querySelector(".SupplierButton_root.ticked"), named = (node) => node ? String(node.textContent).trim() : "";
        const on = picked && seen(rect(picked)) ? rect(picked) : null, about = screen.querySelector(".EngineChoice_statsTitle");
        const supplier = on && { name: named(picked.querySelector(".SupplierButton_manufacturerNameBox")), left: on.left, top: on.top, width: on.width, height: on.height,
            shown: named(screen.querySelector(".EngineChoice_focusInfoTitle")), stats: about ? rect(about).top : null };
        return { supplier: supplier, statsLeft: end, left: right + gap, width: width, tops: [cards[0].top, last.top], height: cards[0].height, below: last.bottom + gap * 0.7, end: rect(stats).right };
    }

    // ---- drawing ----

    function press(node, action) {
        node.style.cursor = "pointer";
        node.addEventListener("click", (e) => { e.stopPropagation(); action(); });
        for (const name of ["mousedown", "mouseup"]) node.addEventListener(name, (e) => e.stopPropagation());
        return node;
    }

    // Only one tick on the screen: with an engine of your own picked, the supplier's is hidden and its label says how long it's for.
    // A style rule does it, so the game's own cards are never changed.
    function oneTick(on) {
        const old = document.getElementById("f1mod-one-tick");
        if (on === Boolean(old)) return;
        if (old) { old.parentNode.removeChild(old); return; }
        const style = document.createElement("style");
        style.id = "f1mod-one-tick";
        style.textContent = ".SupplierButton_root .SupplierButton_tickBox { opacity: 0; }";
        (document.head || document.body).appendChild(style);
    }

    function badge(card, text, quiet) {
        const line = box(card, { position: "absolute", left: "0", bottom: "0.6rem", width: "100%", justifyContent: "center", pointerEvents: "none" });
        title(line, text, { pointerEvents: "none", backgroundColor: quiet ? "rgba(28, 28, 41, 0.85)" : CREAM, color: quiet ? CREAM : DARK, fontSize: "1.05rem", padding: "0.2rem 0.8rem", borderRadius: "0.33rem" });
    }

    function markSupplier(at) {
        const s = at.supplier, until = data.debut ? "Until " + data.debut : "Until yours is ready";
        if (!s) return;
        badge(box(holder, { position: "absolute", left: s.left + "px", top: s.top + "px", width: s.width + "px", height: s.height + "px", pointerEvents: "none" }), until, true);
        if (s.stats !== null && s.shown === s.name) {
            const line = box(holder, { position: "absolute", left: at.statsLeft + "px", top: s.stats + "px", width: at.end - at.statsLeft + "px", justifyContent: "flex-end", pointerEvents: "none" });
            words(line, s.name + ", " + until.toLowerCase(), { color: CYAN });
        }
    }

    function remove(parent, action) {
        const node = box(parent, { marginLeft: "1.2rem", padding: "0.15rem 0.8rem", borderRadius: "0.33rem", backgroundColor: "#2f3044", color: CREAM, fontSize: "1rem", whiteSpace: "nowrap", pointerEvents: "auto" }, "Remove");
        node.addEventListener("mouseenter", () => { node.style.backgroundColor = RED; });
        node.addEventListener("mouseleave", () => { node.style.backgroundColor = "#2f3044"; });
        node.setAttribute("data-f1mod", "remove");
        press(node, action);
    }

    function card(at, top, key, name, under, ticked, action) {
        const lit = ticked || over === key;
        const node = box(holder, { position: "absolute", left: at.left + "px", top: top + "px", width: at.width + "px", height: at.height + "px", padding: "0.3rem",
            border: (lit ? "0.2rem solid " + CREAM : "0.1rem solid rgba(248, 244, 240, 0.5)"), borderRadius: "0.35rem 0.35rem 1.1rem 0.35rem", backgroundColor: DARK, pointerEvents: "auto" });
        const inside = box(node, { flex: "1 1 auto", flexDirection: "column", alignItems: "center", justifyContent: "center", position: "relative", overflow: "hidden",
            border: "0.1rem solid rgba(248, 244, 240, " + (lit ? "0.55" : "0.2") + ")", borderRadius: "0.2rem 0.2rem 0.8rem 0.2rem",
            backgroundImage: "linear-gradient(180deg, " + TINTS[key] + " 0%, " + DARK + " 100%)" });
        box(inside, { width: "4.45rem", height: "4.45rem", opacity: "0.5", backgroundImage: "url(img/icons/powertrainDetailed.svg)", backgroundSize: "contain", backgroundRepeat: "no-repeat", backgroundPosition: "center" });
        title(inside, name, { fontSize: "1.45rem", borderBottom: "0.12rem solid " + (lit ? RED : "rgba(0, 0, 0, 0)"), paddingBottom: "0.15rem" });
        words(inside, under, { color: ticked ? CYAN : CREAM, opacity: ticked ? "1" : "0.7", fontSize: "1rem", marginTop: "0.35rem" });
        if (ticked) {
            const tick = box(inside, { position: "absolute", left: "0", top: "0", width: "2.65rem", height: "1.75rem", backgroundColor: CREAM, borderRadius: "0 0 0.5rem 0", alignItems: "center", justifyContent: "center" });
            box(tick, { width: "0.85rem", height: "0.45rem", borderLeft: "0.17rem solid " + DARK, borderBottom: "0.17rem solid " + DARK, transform: "rotate(-45deg)", marginTop: "-0.2rem" });
        }
        if (ticked) badge(node, data.debut ? "From " + data.debut : "Once it's ready");
        node.setAttribute("data-f1mod", key);
        node.addEventListener("mouseenter", () => { if (over !== key) { over = key; soon(); } });
        node.addEventListener("mouseleave", (e) => { const r = rect(node); if (over === key && !(e.clientX > r.left && e.clientX < r.right && e.clientY > r.top && e.clientY < r.bottom)) { over = ""; soon(); } });
        press(node, action);
    }

    function chip(parent, text, under, chosen, action) {
        const look = (hover) => ({ backgroundColor: chosen ? CREAM : hover ? "#4a4c68" : "#2f3044", color: chosen ? DARK : CREAM });
        const node = box(parent, Object.assign({ flex: "1 1 0", minWidth: "0", flexDirection: "column", padding: "0.3rem 0.7rem", marginRight: "0.4rem", borderRadius: "0.33rem", pointerEvents: "auto" }, look(false)));
        box(node, { fontSize: "1.05rem", fontWeight: "bold", whiteSpace: "nowrap" }, text);
        box(node, { fontSize: "0.85rem", opacity: "0.75", whiteSpace: "nowrap" }, under);
        const paint = (style) => { for (const key in style) node.style[key] = style[key]; };
        node.addEventListener("mouseenter", () => paint(look(true)));
        node.addEventListener("mouseleave", () => paint(look(false)));
        node.setAttribute("data-f1mod", "chip");
        press(node, action);
    }

    const time = () => data.debut ? "It races in " + data.debut + ", so you have " + data.seasons + (data.seasons === 1 ? " season" : " seasons") + " to build it."
        : "It races when the next overhaul comes. None has been announced yet.";
    const costs = (c) => money(c.upfront) + " now, then " + money(c.rest) + " more before it races.";

    // Redrawing replaces the card under the mouse, and a click is lost if its card goes between the press and the release
    document.addEventListener("mousedown", () => { pressed = Date.now(); }, true);
    document.addEventListener("mouseup", () => { pressed = 0; }, true);
    const soon = () => setTimeout(draw, 30);

    function draw() {
        if (!holder || (pressed && Date.now() - pressed < 1500)) return;  // the next look draws it
        const at = measure();
        if (!at) return;
        const look = JSON.stringify([at, data, problem, open, over]);
        if (look === drawn) return;  // nothing new, so leave what's under the mouse alone
        drawn = look;
        while (holder.firstChild) holder.removeChild(holder.firstChild);
        const info = box(holder, { position: "absolute", left: at.left + "px", top: at.below + "px", width: Math.max(300, at.end - at.left - 20) + "px", flexDirection: "column", alignItems: "flex-start",
            borderLeft: "0.12rem solid rgba(248, 244, 240, 0.5)", paddingLeft: "1.1rem" });
        const note = (text, style) => words(info, text, Object.assign({ marginBottom: "0.2rem" }, style));
        const head = (text) => {
            const line = box(info, { alignItems: "center", marginBottom: "0.2rem" });
            title(line, text, { color: DIM, fontSize: "1.1rem", fontWeight: "normal" });
            return line;
        };
        if (problem) note(problem, { color: "#fe4767" });
        oneTick(Boolean(data && !data.mine && data.chosen && at.supplier));
        if (!data) return;

        if (data.mine) {  // already being built: nothing to choose
            if (data.mine.debut) markSupplier(at);
            head(data.mine.name);
            note("Your own engine is in development" + (data.mine.debut ? " and races in " + data.mine.debut + "." : "."));
            note("Factory paid: " + money(data.mine.paid) + " of " + money(data.mine.total) + ". Pick who you race with until then.");
            return;
        }
        if (data.cant_start) { note(data.cant_start + "."); return; }

        const chosen = data.chosen, alone = Boolean(chosen && !chosen.partner), partner = chosen && chosen.partner;
        const pick = (on, who) => { open = false; ask({ on: on, partner: who }); };
        card(at, at.tops[0], "alone", "Create your own", alone ? "In development" : money(data.costs.alone.upfront + data.costs.alone.rest), alone, () => { if (!alone) pick(true, null); });
        card(at, at.tops[1], "partner", partner || "Partner", partner ? "In development" : money(data.costs.partner.upfront + data.costs.partner.rest), Boolean(partner), () => { if (!partner) { open = !open; draw(); } });
        if (chosen) markSupplier(at);

        const late = data.seasons === 1 ? " That's a late start, so expect to begin behind." : "";
        const meanwhile = "Until then you race with " + (chosen && at.supplier ? at.supplier.name + "." : "the supplier you pick.");
        const showing = open || over === "partner" ? "partner" : over === "alone" || alone ? "alone" : partner ? "partner" : "";
        let line;
        if (showing === "alone") {
            line = head(data.alone.engine);
            note("Your own engine, heritage " + data.alone.heritage + ". " + time() + late);
            note(costs(data.costs.alone) + " " + meanwhile);
        } else if (showing === "partner") {
            const with_ = data.partners.filter((p) => p.name === partner)[0];
            line = head(with_ ? with_.engine : "Build it with a carmaker");
            note(with_ ? "Heritage " + with_.heritage + ". " + with_.name + " pays " + money(with_.pays) + " a year towards projects." : "They pay part of it and bring their racing history.");
            note(time() + late);
            note(costs(data.costs.partner) + " " + meanwhile);
        } else {
            head("Your own engine");
            note("Build one next to the supplier you race with. " + time() + late);
        }
        if ((showing === "alone" && alone) || (showing === "partner" && partner)) remove(line, () => pick(false, null));
        if (open || partner) {
            const line = box(info, { marginTop: "0.4rem", width: "100%" });
            for (const p of data.partners) chip(line, p.name, "Heritage " + p.heritage + "  \u00b7  " + money(p.pays) + " a year", p.name === partner, () => { if (p.name !== partner) pick(true, p.name); });
        }
    }

    // Clicking the supplier you already have goes back to just that one: its tick is hidden, so nothing else would happen.
    // A supplier picked a moment ago doesn't count, or a double click would do it by accident.
    document.addEventListener("click", (e) => {
        if (!holder || !data || data.mine || !data.chosen || !supplier || Date.now() - since < 700) return;
        for (const card of document.querySelectorAll(".SupplierButton_root")) {
            const name = card.querySelector(".SupplierButton_manufacturerNameBox");
            if (card.contains(e.target) && name && String(name.textContent).trim() === supplier) { open = false; ask({ on: false, partner: null }); }
        }
    }, true);

    function look() {
        const at = document.body && measure(), named = at && at.supplier ? at.supplier.name : "";
        if (named !== supplier) { supplier = named; since = Date.now(); }
        const now = at ? JSON.stringify(at) : "";
        if (now !== place) { place = now; if (now) return; }  // wait until the screen has stopped moving
        if (!now) {
            if (holder && holder.parentNode) holder.parentNode.removeChild(holder);
            holder = null;
            oneTick(false);
            data = null;
            open = false;
            over = problem = drawn = "";
            return;
        }
        if (!holder) {
            holder = box(document.body, { position: "absolute", left: "0", top: "0", width: "100%", height: "100%", zIndex: "50", pointerEvents: "none", fontFamily: "ParagraphFont, sans-serif" });
            holder.setAttribute("data-f1mod", "cards");
            ask(null);
        } else if (Date.now() - asked > ASK_EVERY && !asking) ask(null);
        draw();
    }

    setInterval(() => { try { look(); } catch (e) { /* the game is redrawing its screen: try again next time */ } }, LOOK_EVERY);
})();
