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
    let raceWith = "";  // the supplier picked to race with until an engine of your own is ready
    let byUs = false, byHand = "";  // we're clicking a supplier's card ourselves; or it didn't work, so the player has to
    let refused = false, toldYears = false, fixed = 0;  // about the deal with a supplier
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

    function nameOf(button) {
        const name = button.querySelector(".SupplierButton_manufacturerNameBox");
        return name ? String(name.textContent).trim() : "";
    }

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
        // The supplier that's ticked on the game's own cards
        const buttons = Array.prototype.slice.call(screen.querySelectorAll(".SupplierButton_root")), ticked = buttons.filter((b) => b.classList.contains("ticked"))[0];
        const supplier = ticked ? nameOf(ticked) : "";
        return { supplier: supplier, suppliers: buttons.map(nameOf), from: cards[0].left, to: right, left: right + gap, width: width, tops: [cards[0].top, last.top], height: cards[0].height, below: last.bottom + gap * 0.7, end: rect(stats).right };
    }

    // ---- drawing ----

    function press(node, action) {
        node.style.cursor = "pointer";
        node.addEventListener("click", (e) => { e.stopPropagation(); action(); });
        for (const name of ["mousedown", "mouseup"]) node.addEventListener(name, (e) => e.stopPropagation());
        return node;
    }

    // The six cards are one choice, so there's only one tick: with an engine of your own picked, the supplier's is hidden.
    // Set on the tick itself: the game's menus keep using a style rule even after it's taken off the page.
    function oneTick(on) {
        for (const tick of document.querySelectorAll(".SupplierButton_tickBox")) {
            const hidden = tick.getAttribute("data-f1mod-hidden") === "yes";
            if (on === hidden) continue;
            tick.style.opacity = on ? "0" : "1";
            tick.setAttribute("data-f1mod-hidden", on ? "yes" : "no");
        }
    }

    function badge(card, text) {
        const line = box(card, { position: "absolute", left: "0", bottom: "0.6rem", width: "100%", justifyContent: "center", pointerEvents: "none" });
        title(line, text, { pointerEvents: "none", backgroundColor: CREAM, color: DARK, fontSize: "1.05rem", padding: "0.2rem 0.8rem", borderRadius: "0.33rem" });
    }

    function remove(parent, action, text) {
        const node = box(parent, { marginLeft: "1.2rem", padding: "0.15rem 0.8rem", borderRadius: "0.33rem", backgroundColor: "#2f3044", color: CREAM, fontSize: "1rem", whiteSpace: "nowrap", pointerEvents: "auto" }, text || "Remove");
        node.addEventListener("mouseenter", () => { node.style.backgroundColor = RED; });
        node.addEventListener("mouseleave", () => { node.style.backgroundColor = "#2f3044"; });
        node.setAttribute("data-f1mod", "remove");
        press(node, action);
    }

    // The supplier's name as the game shows it, for a deal that knows it as the save does ("Honda" is "Honda RBPT")
    const signedWith = (at) => data.deal && data.deal.locked ? at.suppliers.filter((n) => n.indexOf(data.deal.card || data.deal.maker) === 0)[0] || "" : "";

    // Under the game's suppliers: who you're signed with, who to race with until your own engine is ready, or how long to sign for
    function supplierPanel(at) {
        const deal = data.deal, held = signedWith(at), debut = data.mine ? data.mine.debut : data.chosen ? data.debut : null, own = data.mine || data.chosen;
        if (!deal && !own) return;
        const side = box(holder, { position: "absolute", left: at.from + "px", top: at.below + "px", paddingTop: "4.6rem", width: at.to - at.from + "px", flexDirection: "column", alignItems: "flex-start" });
        const line = box(side, { alignItems: "center", marginBottom: "0.45rem" });
        const say = (text, colour) => title(line, text, { color: colour, fontSize: "1.15rem" });
        const add = (text, colour) => words(line, text, { color: colour || DIM, marginLeft: "1rem" });
        if (held) {
            say("Signed with " + (deal.card && deal.card !== deal.maker ? deal.maker : held) + " until the end of " + deal.last, CREAM);
            add(refused ? "You can't switch before then." : debut === deal.last + 1 ? "Then your own engine takes over." : "", refused ? "#fe4767" : DIM);
            const row = box(side, {});
            chip(row, "Leave the deal", money(deal.leave), false, () => ask({ leave: true }));
            return;
        }
        if (own) {
            const until = debut ? "until " + debut : "until yours is ready", done = raceWith && raceWith === at.supplier;
            say(done ? "Racing with " + raceWith + " " + until : "Who do you race with " + until + "?", done ? CREAM : CYAN);
            if (byHand) add("Click " + byHand + "'s card above to finish.", "#fe4767");
            else if (deal && debut === deal.season + 1) add("A one-year deal costs " + money(deal.short) + " extra.");
            else if (!done && at.supplier) add("If you don't pick, it's " + at.supplier + ".");
            const row = box(side, { width: "100%" });
            for (const name of at.suppliers) chip(row, name, "", done && name === raceWith, () => useSupplier(name));
        } else {
            say("How long do you sign with " + (at.supplier || "your supplier") + "?", CYAN);
            const row = box(side, { width: "100%" });
            for (const o of deal.options) chip(row, o.years + " years", "Until the end of " + o.until, o.years === (deal.years || deal.usual), () => ask({ years: o.years }));
        }
        if (data.leaving) remove(line, () => ask({ leave: false }), "Keep the old deal");
    }

    // Picks a supplier the way the player would, by clicking its card, so the game itself makes the change
    function clickCard(name) {
        const card = Array.prototype.filter.call(document.querySelectorAll(".SupplierButton_root"), (b) => nameOf(b) === name)[0];
        if (!card || card.classList.contains("ticked")) return;
        byUs = true;
        try { for (const kind of ["mouseover", "mousedown", "mouseup", "click"]) (card.querySelector(".SupplierButton_manufacturerNameBox") || card).dispatchEvent(new MouseEvent(kind, { bubbles: true, cancelable: true, view: window })); } finally { byUs = false; }
        // The game ticks the card when it next draws it, so hide that on the same frame instead of letting it flash
        const end = Date.now() + 1000;
        const hide = () => { if (data && data.chosen && !data.mine) oneTick(true); if (Date.now() < end) requestAnimationFrame(hide); };
        hide();
    }

    function useSupplier(name) {
        byHand = "";
        raceWith = name;
        clickCard(name);
        setTimeout(() => { const at = measure(); if (raceWith === name && at && at.supplier !== name) { byHand = name; draw(); } }, 700);
        draw();
    }

    function pick(on, partner) {
        open = refused = false;
        byHand = "";
        if (!on || !data.chosen) raceWith = "";  // a new choice, so ask again
        data.chosen = on ? { partner: partner } : null;  // shown at once; the panel's answer follows
        ask({ on: on, partner: partner });
        draw();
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

    function chip(parent, text, under, chosen, action, inLine) {
        const look = (hover) => ({ backgroundColor: chosen ? CREAM : hover ? "#4a4c68" : "#2f3044", color: chosen ? DARK : CREAM });
        const node = box(parent, Object.assign({ flex: "1 1 0", minWidth: "0", flexDirection: "column", padding: "0.3rem 0.7rem", marginRight: "0.4rem", borderRadius: "0.33rem", pointerEvents: "auto" }, look(false), inLine ? { flexDirection: "row", justifyContent: "space-between", alignItems: "center", padding: "0.15rem 0.4rem", marginBottom: "0.3rem" } : {}));
        box(node, { fontSize: inLine ? "0.9rem" : "1.05rem", fontWeight: "bold", whiteSpace: "nowrap" }, text);
        if (under) box(node, { fontSize: inLine ? "0.8rem" : "0.85rem", opacity: "0.75", whiteSpace: "nowrap" }, under);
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
    for (const kind of ["mousedown", "mouseup", "click"]) document.addEventListener(kind, onSupplier, true);
    const soon = () => setTimeout(draw, 30);

    function draw() {
        if (!holder || (pressed && Date.now() - pressed < 1500)) return;  // the next look draws it
        const at = measure();
        if (!at) return;
        oneTick(Boolean(data && !data.mine && data.chosen));
        const look = JSON.stringify([at, data, problem, open, over, raceWith, byHand, refused]);
        if (look === drawn) return;  // nothing new, so leave what's under the mouse alone
        drawn = look;
        while (holder.firstChild) holder.removeChild(holder.firstChild);
        const info = box(holder, { position: "absolute", left: at.left + "px", top: at.below + "px", width: (START ? Math.max(300, at.end - at.left - 20) : at.width) + "px", flexDirection: "column", alignItems: "flex-start",
            borderLeft: "0.12rem solid rgba(248, 244, 240, 0.5)", paddingLeft: START ? "1.1rem" : "0.8rem" });
        const note = (text, style) => words(info, text, Object.assign({ marginBottom: "0.2rem" }, START ? {} : { fontSize: "1rem", whiteSpace: "normal" }, style));
        const head = (text) => {
            const line = box(info, { alignItems: "center", marginBottom: "0.2rem" });
            title(line, text, { color: DIM, fontSize: START ? "1.1rem" : "0.95rem", fontWeight: "normal" });
            return line;
        };
        if (problem) note(problem, { color: "#fe4767" });
        if (!data) return;
        for (const r of data.renamed || []) note(r.game + " is now " + r.now + ".");

        if (data.mine) {  // already being built: nothing to choose
            head(data.mine.name);
            note("In development" + (data.mine.debut ? ", races in " + data.mine.debut + "." : "."));
            note("Factory paid: " + money(data.mine.paid) + " of " + money(data.mine.total) + ".");
            supplierPanel(at);
            return;
        }
        if (data.cant_start) { note(data.cant_start + "."); if (data.future && !data.future.on_hold) note("You can change that under Engines, Rules."); supplierPanel(at); return; }

        const chosen = data.chosen, alone = Boolean(chosen && !chosen.partner), partner = chosen && chosen.partner;
        card(at, at.tops[0], "alone", "Create your own", alone ? "In development" : money(data.costs.alone.upfront + data.costs.alone.rest), alone, () => { if (!alone) pick(true, null); });
        card(at, at.tops[1], "partner", partner || "Partner", partner ? "In development" : money(data.costs.partner.upfront + data.costs.partner.rest), Boolean(partner), () => { if (!partner) { open = !open; draw(); } });

        supplierPanel(at);
        const late = data.seasons === 1 ? " That's a late start, so expect to begin behind." : "";
        const meanwhile = signedWith(at) || raceWith && raceWith === at.supplier ? "Until then you race with " + (signedWith(at) || raceWith) + "." : "You still need a supplier until then.";
        // The game shows what suppliers cost on the right during a career, so there's only room for a few short lines
        const facts = (what, price) => {
            if (START) { note(what + " " + time() + late); note(costs(price) + " " + meanwhile); return; }
            note(what);
            note(data.debut ? "Races in " + data.debut + (data.seasons === 1 ? ", a late start." : ". " + data.seasons + " seasons to build it.") : "Races at the next overhaul.");
            note(money(price.upfront) + " now, " + money(price.rest) + " more by then.");
        };
        const showing = open || over === "partner" ? "partner" : over === "alone" || alone ? "alone" : partner ? "partner" : "";
        let line;
        if (showing === "alone") {
            line = head(data.alone.engine);
            facts(START ? "Your own engine, heritage " + data.alone.heritage + "." : "Heritage " + data.alone.heritage + ", all your own.", data.costs.alone);
        } else if (showing === "partner") {
            const with_ = data.partners.filter((p) => p.name === partner)[0];
            line = head(with_ ? with_.engine : "Build it with a carmaker");
            facts(with_ ? "Heritage " + with_.heritage + ". " + (START ? with_.name + " pays " + money(with_.pays) + " a year towards projects." : "Pays " + money(with_.pays) + " a year.") : "They pay part of it" + (START ? " and bring their racing history." : "."), data.costs.partner);
        } else {
            head("Your own engine");
            note(START ? "Build one next to the supplier you race with. " + time() + late : "Build one next to your supplier.");
        }
        if ((showing === "alone" && alone) || (showing === "partner" && partner)) remove(line, () => pick(false, null));
        if (open || partner) {
            const choose = (p) => () => { if (p.name !== partner) pick(true, p.name); };
            for (let n = 0; n < data.partners.length; n += START ? 4 : 2) {
                const row = box(info, { marginTop: n ? "0" : "0.3rem", width: "100%" });
                for (const p of data.partners.slice(n, n + (START ? 4 : 2))) {
                    chip(row, p.name, START ? "Heritage " + p.heritage + "  \u00b7  " + money(p.pays) + " a year" : money(p.pays), p.name === partner, choose(p), !START);
                }
            }
        }
    }

    // Clicking any of the game's suppliers picks that one instead of an engine of your own. While you're signed with one, the others can't be.
    function onSupplier(e) {
        if (byUs || !holder || !data) return;
        const card = Array.prototype.filter.call(document.querySelectorAll(".SupplierButton_root"), (b) => b.contains(e.target))[0], at = card && measure();
        if (!at) return;
        const name = nameOf(card), held = signedWith(at);
        if (held && name !== held) {
            e.preventDefault();
            e.stopPropagation();
            if (e.type === "click") { refused = true; draw(); }
            return;
        }
        if (e.type !== "click" || data.mine || !data.chosen) return;
        if (byHand === name) { byHand = ""; return; }
        pick(false, null);
    }

    // The game opens this screen every winter, so put it on the supplier you're signed with. Note the usual length until another is picked.
    function followDeal(at) {
        const held = signedWith(at);
        if (held && at.supplier !== held && Date.now() - fixed > 2000) { fixed = Date.now(); clickCard(held); }
        if (data.deal && !data.deal.locked && !data.deal.years && !toldYears && !asking) { toldYears = true; ask({ years: data.deal.usual }); }
    }

    function look() {
        const at = document.body && measure();
        const now = at ? JSON.stringify(at) : "";
        if (now !== place) { place = now; if (now) return; }  // wait until the screen has stopped moving
        if (!now) {
            if (holder && holder.parentNode) holder.parentNode.removeChild(holder);
            holder = null;
            oneTick(false);
            data = null;
            open = refused = toldYears = false;
            over = problem = drawn = "";
            return;
        }
        if (!holder) {
            holder = box(document.body, { position: "absolute", left: "0", top: "0", width: "100%", height: "100%", zIndex: "50", pointerEvents: "none", fontFamily: "ParagraphFont, sans-serif" });
            holder.setAttribute("data-f1mod", "cards");
            ask(null);
        } else if (Date.now() - asked > ASK_EVERY && !asking) ask(null);
        if (data) followDeal(at);
        draw();
    }

    setInterval(() => { try { look(); } catch (e) { /* the game is redrawing its screen: try again next time */ } }, LOOK_EVERY);
})();
