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
    const SECTIONS = ["Performance", "Durability"];
    const TABS = ["OVERVIEW", "DEVELOPMENT", "ENGINE RULES", "CAR RULES", "SEASON", "PRESEASON"];
    const CAP_STEP = 5000000;
    let button = null, overlay = null, request = 0, tab = "OVERVIEW";
    let target = null;     // which engine is being worked on
    const picks = {};  // what's selected for each part, until it's started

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

    const signed = (n) => (n > 0 ? "+" : n < 0 ? "\u2212" : "") + Math.abs(n);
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

    // Asks for the numbers, or with a choice sends it first. Either way the answer is the whole page, up to date.
    function ask(choice, done) {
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
            if (choice) {
                x.open("POST", PANEL.replace("engines.json", "choose"));
                x.setRequestHeader("Content-Type", "text/plain");
                x.send(JSON.stringify(choice));
            } else {
                x.open("GET", PANEL + "?t=" + Date.now() + "&layout=" + layout());
                x.send();
            }
        } catch (e) {
            finish(null, off);
        }
    }

    function choose(choice) {
        ask(choice, (data, problem) => { if (overlay) draw(data, problem); });
    }

    // ---- the page ----

    // A dark panel like the game's. The one that is yours gets the frame the game puts round a selected panel.
    function panel(parent, framed, style, padding) {
        const outer = column(parent, Object.assign({ borderRadius: "0.7rem", padding: "0.22rem", backgroundColor: C.panel,
            border: "0.22rem solid " + (framed ? C.cream : "rgba(28, 28, 41, 0)") }, style));
        return column(outer, { flex: "1 1 auto", borderRadius: "0.45rem", padding: padding || "1.2rem",
            border: "0.11rem solid " + (framed ? "#898a91" : "rgba(137, 138, 145, 0.35)") });
    }

    // `makers` is how many cards share the screen: the more there are, the smaller the writing
    function statRow(parent, m, s, rank, makers) {
        const tight = makers > 5;
        const line = column(parent, { backgroundColor: C.row, marginBottom: "0.17rem", padding: tight ? "0 0.5rem" : "0 0.7rem", height: m.stats.length > 5 ? "2.7rem" : "3.1rem", justifyContent: "center" });
        const top = row(line, { justifyContent: "space-between" });
        box(top, { color: C.cream, fontSize: tight ? "0.92rem" : makers > 4 ? "1rem" : "1.15rem", whiteSpace: "nowrap" },
            tight && s.section === "Durability" ? s.label.replace(" durability", "") : makers > 6 ? s.label.replace(" resistance", "") : s.label);  // it says so in the title above
        const right = row(top);
        if (s.change) box(right, { color: s.change > 0 ? C.up : C.down, fontSize: tight ? "0.92rem" : "1.1rem", marginRight: tight ? "0.4rem" : "0.8rem" }, signed(s.change));
        box(right, { color: C.cream, fontSize: tight ? "1.15rem" : "1.3rem", fontWeight: "bold" }, s.value === null ? "\u2013" : s.value.toFixed(1));
        box(right, { color: C.dim, fontSize: tight ? "0.92rem" : "1.05rem", width: tight ? "2.1rem" : "2.8rem", justifyContent: "flex-end" }, rank ? place(rank) : "");
        if (s.bar !== null) {
            const track = box(line, { width: "100%", height: "0.2rem", marginTop: "0.25rem", backgroundColor: "rgba(248, 244, 240, 0.12)" });
            box(track, { width: (s.bar * 100).toFixed(1) + "%", height: "100%", backgroundColor: m.colour });
        }
    }

    function overview(parent, data) {
        const cards = row(parent, { alignItems: "stretch" }), many = data.makers.length, tight = many > 5;
        data.makers.forEach((m, i) => {
            const card = panel(cards, m.yours, { flex: "1 1 0", minWidth: "0", marginRight: i < many - 1 ? (tight ? "0.6rem" : "1.1rem") : "0" }, tight ? "1.2rem 0.6rem" : "1.2rem");
            const title = row(card, many > 6 ? { height: "1.6rem" } : {});
            slashes(title, "1.1rem", m.colour);
            heading(title, m.name, many > 6 && m.name.length > 9 ? Math.max(0.7, 12 / m.name.length).toFixed(2) + "rem" : tight ? "1.3rem" : "1.5rem", C.cream);
            box(card, { color: m.yours ? C.up : C.dim, fontSize: "1.05rem", margin: "0.3rem 0 0.5rem 0", whiteSpace: "nowrap", overflow: "hidden" }, m.yours ? "Your engine" : (many > 6 ? "" : "Works team: ") + m.works);
            const history = row(card);
            label(history, "Heritage " + m.heritage, { marginRight: "0.7rem", whiteSpace: "nowrap" });
            meter(history, m.heritage / 100, m.colour, { flex: "1 1 0" });
            label(card, m.record, { color: C.dim, fontSize: "0.95rem", height: "2.3rem", margin: "0.2rem 0 0.5rem 0", overflow: "hidden", alignItems: "flex-start" });
            for (const name of SECTIONS) {
                box(card, { backgroundColor: C.head, color: C.cream, fontSize: "1.05rem", height: "2.1rem", padding: "0 0.7rem", alignItems: "center",
                    marginTop: name === SECTIONS[0] ? "0" : "0.8rem", marginBottom: "0.17rem" }, name);
                for (let n = 0; n < m.stats.length; n++) {
                    const s = m.stats[n];
                    if (s.section === name) statRow(card, m, s, s.value === null ? 0 : 1 + data.makers.filter((o) => o.stats[n].value > s.value).length, many);
                }
            }
            box(card, { color: C.cream, fontSize: "1.05rem", textTransform: "uppercase", margin: "1.2rem 0 0.5rem 0" }, "Supplies");
            for (const team of m.supplies) {
                const line = row(card, { height: "2.2rem", backgroundColor: C.item, borderBottom: "0.11rem solid " + C.edge, borderRadius: "0.33rem", marginBottom: "0.33rem", overflow: "hidden" });
                box(line, { width: "0.33rem", height: "100%", backgroundColor: team.colour, marginRight: "0.7rem", flexShrink: "0" });
                box(line, { color: C.cream, fontSize: many > 6 && team.name.length > 17 ? "0.9rem" : "1.1rem", whiteSpace: "nowrap" }, team.name);
            }
        });
        box(parent, { color: C.dark, fontSize: "1rem", marginTop: "0.9rem" },
            "Rank is among engine makers. " + (data.runs.length ? "+ and \u2212 show the last development run, " + data.runs[0].date + "." : ""));
    }

    const money = (n) => (n < 0 ? "\u2212" : "") + "$" + (Math.abs(n) / 1e6).toFixed(1) + "M";
    const range = (g, unit) => (g[0] === g[1] ? "+" + g[1].toFixed(1) : "+" + Math.max(0, g[0]).toFixed(1) + " to +" + g[1].toFixed(1)) + unit;
    const label = (parent, text, style) => box(parent, Object.assign({ color: C.cream, fontSize: "1.05rem" }, style), text);

    function press(parent, text, style, look, action) {
        const node = box(parent, Object.assign({ height: "2.2rem", padding: "0 1rem", alignItems: "center", justifyContent: "center", borderRadius: "0.33rem",
            fontSize: "1.05rem", whiteSpace: "nowrap", flexShrink: "0" }, style), text);
        return clickable(node, look, look === LIT ? { backgroundColor: "#ffffff", color: C.dark } : { backgroundColor: "#4a4c68", color: C.cream }, action);
    }

    function meter(parent, share, colour, style) {
        const track = box(parent, Object.assign({ height: "0.35rem", backgroundColor: "rgba(248, 244, 240, 0.12)" }, style));
        box(track, { width: (Math.max(0, Math.min(1, share)) * 100).toFixed(1) + "%", height: "100%", backgroundColor: colour });
    }

    // What's chosen but not in the save yet, and anything that couldn't be done
    function notices(parent, p) {
        for (const problem of p.problems) {
            const line = row(parent, { backgroundColor: C.panel, borderLeft: "0.3rem solid " + C.down, padding: "0.6rem 1rem", marginBottom: "0.6rem", borderRadius: "0.33rem", flexShrink: "0" });
            label(line, "Couldn't do that: " + problem + ".");
        }
        if (!p.waiting.length) return;
        const line = row(parent, { backgroundColor: C.panel, borderLeft: "0.3rem solid " + C.up, padding: "0.5rem 1rem 0.1rem 1rem", marginBottom: "0.8rem", borderRadius: "0.33rem", flexWrap: "wrap", flexShrink: "0" });
        label(line, "Happens when you close the game:", { marginRight: "1rem", marginBottom: "0.4rem", color: C.dim });
        for (const c of p.waiting) {
            const chip = row(line, { height: "2rem", padding: "0 0.3rem 0 0.8rem", marginRight: "0.6rem", marginBottom: "0.4rem", borderRadius: "0.33rem", backgroundColor: C.item });
            label(chip, c.label, { marginRight: "0.5rem" });
            press(chip, "Undo", { height: "1.5rem", padding: "0 0.6rem", fontSize: "0.95rem" }, { backgroundColor: C.edge, color: C.cream }, () => choose({ kind: "forget", id: c.id }));
        }
    }

    function running(card, part, colour) {
        const j = part.project, stat = part.stats.filter((s) => s.stat === j.stat)[0];
        label(card, stat.key, { fontSize: "1.3rem", fontWeight: "bold", marginTop: "0.8rem" });
        label(card, j.push + " push  \u00b7  " + money(j.cost), { color: C.dim, margin: "0.2rem 0 1rem 0" });
        meter(card, j.done / j.needed, colour, { width: "100%", height: "0.5rem" });
        const left = j.needed - j.done;
        label(card, j.waiting ? "Starts when you close the game" : j.ready ? "Finished: counted when you close the game" :
            left + (left === 1 ? " race to go" : " races to go"), { marginTop: "0.6rem" });
        box(card, { flex: "1 1 auto" });
        if (j.waiting) press(card, "Undo", { marginTop: "1rem" }, IDLE, () => choose({ kind: "forget", id: j.waiting }));
        else if (!j.ready) press(card, "Cancel, get " + money(j.refund) + " back", { marginTop: "1rem" }, IDLE, () => choose({ kind: "cancel", project: j.id }));
    }

    function behindEngine(parent, p) {
        const line = row(parent, { marginLeft: "auto", height: "2.2rem", padding: "0 0.4rem 0 1rem", borderRadius: "0.33rem", backgroundColor: C.panel });
        for (const b of p.behind_engine) {
            const item = row(line, { marginRight: "1.1rem" });
            label(item, b.label + "  " + b.value, { marginRight: "0.5rem" });
            meter(item, b.strength, b.strength < 0.4 ? C.down : C.up, { width: "3.5rem" });
        }
    }

    function chooser(card, title, part, p, data, where) {
        const unit = where.key === "regs" ? "%" : "";
        const open = part.stats.filter((s) => !s.blocked);
        const spot = where.key + part.part, pick = picks[spot] = picks[spot] || { stat: null, push: "normal" };
        if (!open.some((s) => s.stat === pick.stat)) pick.stat = open.length ? open[0].stat : null;
        const names = row(card, { marginTop: "0.8rem", marginBottom: "0.6rem" });
        for (const s of part.stats) {
            const chosen = s.stat === pick.stat;
            const node = column(names, { flex: "1 1 0", minWidth: "0", height: "3.4rem", marginRight: s === part.stats[part.stats.length - 1] ? "0" : "0.3rem", borderRadius: "0.33rem", alignItems: "center", justifyContent: "center" });
            box(node, { fontSize: "0.95rem", whiteSpace: "nowrap" }, part.stats.length > 2 ? s.key.split(" ")[0] : s.key);
            box(node, { fontSize: "1.1rem", fontWeight: "bold" }, s.value === null ? "\u2013" : unit ? Math.round(s.value) + "%" : s.value.toFixed(1));
            if (s.blocked) { node.style.backgroundColor = C.row; node.style.color = "#85879c"; }
            else clickable(node, chosen ? LIT : IDLE, chosen ? LIT : { backgroundColor: "#4a4c68", color: C.cream }, () => { pick.stat = s.stat; draw(data); });
        }
        if (pick.stat === null) {
            label(card, part.stats[0].blocked, { color: C.dim, marginTop: "0.6rem" });
            return;
        }
        const stat = part.stats.filter((s) => s.stat === pick.stat)[0], me = p.everyone.filter((m) => m.yours)[0], left = p.cap - me.spent;
        if (stat.wrong_way) {
            label(card, "Wrong direction! This research is only worth 40%.", { color: C.down, marginBottom: "0.4rem" });
            press(card, "Change direction, keep 40%", { marginBottom: "0.6rem" }, IDLE, () => choose({ kind: "redirect", part: part.part, stat: stat.stat }));
        }
        label(title, "Expertise " + stat.expertise + (stat.lift ? "  \u00b7  +" + stat.lift.toFixed(1) + " next season" : ""), { color: C.dim, marginLeft: "auto" });
        if (stat.side) label(card, "Can hurt if it fails: " + stat.side, { color: C.dim, fontSize: "0.95rem", marginBottom: "0.4rem" });
        for (const push of p.pushes) {
            const chosen = push.key === pick.push, look = chosen ? LIT : { backgroundColor: C.row, color: C.cream };
            const line = column(card, { marginBottom: "0.25rem", padding: "0.4rem 0.8rem", borderRadius: "0.33rem" });
            const top = row(line, { justifyContent: "space-between" });
            box(top, { fontSize: "1.1rem", fontWeight: "bold" }, push.label);
            box(top, { fontSize: "1.1rem", fontWeight: "bold" }, range(stat.gain[push.key], unit));
            const under = row(line, { justifyContent: "space-between", opacity: "0.75" });
            box(under, { fontSize: "0.95rem" }, push.races + " races  \u00b7  " + money(part.cost[push.key]) + "  \u00b7  " + part.hours[push.key] + " hours");
            box(under, { fontSize: "0.95rem" }, !push.risk ? "No risk" : push.risk + (stat.side ? "% risk of a failure" : "% risk of no gain"));
            clickable(line, look, chosen ? LIT : { backgroundColor: "#4a4c68", color: C.cream }, () => { pick.push = push.key; draw(data); });
        }
        box(card, { flex: "1 1 auto" });
        if (stat.upgrade && me.used >= me.allowed) label(card, "All " + me.allowed + " upgrades for " + p.season + " are used", { color: C.down, marginTop: "0.8rem" });
        else if (part.cost[pick.push] > left) label(card, "Over the cost cap: " + money(Math.max(0, left)) + " left", { color: C.down, marginTop: "0.8rem" });
        else if (part.bench[0] + part.hours[pick.push] > part.bench[1]) label(card, "Not enough test hours: " + Math.max(0, part.bench[1] - part.bench[0]) + " left", { color: C.down, marginTop: "0.8rem" });
        else press(card, "Start for " + money(part.cost[pick.push]), { marginTop: "0.8rem", height: "2.6rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream },
            () => choose({ kind: "start", target: where.key, part: part.part, stat: pick.stat, push: pick.push }));
    }

    let buying = false;  // looking at suppliers to go back to

    // What happens with an engine of your own next season. Nothing changes in the middle of one
    function nextEngine(parent, p, data) {
        const f = p.own.future;
        if (!f) return;
        const now = f.planned, line = row(panel(parent, true, { marginBottom: "0.7rem", flexShrink: "0" }, "0.5rem 1.2rem"), {});
        const option = (text, chosen, action) => press(line, text, { height: "2rem", marginRight: "0.4rem", padding: "0 0.8rem", fontSize: "1rem" }, chosen ? LIT : IDLE, action);
        const send = (what, more) => () => { buying = false; choose(Object.assign({ kind: "future", what: what }, more)); };
        label(line, "Your engine in " + f.season + ":", { fontSize: "1.15rem", fontWeight: "bold", marginRight: "0.8rem" });
        if (f.on_hold) {
            option("Leave " + f.name + " on hold", now.what === "keep", send("keep"));
            option("Bring it back", now.what === "return", send("return"));
            label(line, "It loses ground every season it's away.", { color: C.dim, marginLeft: "0.6rem" });
            return;
        }
        if (buying || now.what === "customer") {
            option("Keep your engine", false, () => { if (now.what === "customer") send("keep")(); else { buying = false; draw(data); } });
            label(line, "Buy from", { color: C.dim, margin: "0 0.6rem" });
            for (const s of f.suppliers) option(s, now.supplier === s, send("customer", { supplier: s, years: now.years || f.usual_years }));
            if (now.what === "customer") {
                label(line, "Seasons", { color: C.dim, margin: "0 0.6rem" });
                for (const y of f.years) option(String(y), now.years === y, send("customer", { supplier: now.supplier, years: y }));
            }
            return;
        }
        option(f.partner ? "Keep " + f.partner : "On your own", now.what === "keep", send("keep"));
        for (const who of f.partners) if (who.name !== f.partner) option(who.name + "  " + money(who.pays), now.partner === who.name, send("partner", { partner: who.name }));
        if (f.partner) option("No partner", now.what === "alone", send("alone"));
        option("Go back to buying engines", false, () => { buying = true; draw(data); });
    }

    // Teams that could race with your engine. They only want one that's better than what they have
    function customers(parent, p) {
        const s = p.own.supply;
        if (!s) return;
        const box_ = panel(parent, true, { marginBottom: "0.7rem", flexShrink: "0" }, "0.5rem 1.2rem");
        const line = row(box_, { flexWrap: "wrap" });
        label(line, "Sell your engine from " + s.season + ":", { fontSize: "1.15rem", fontWeight: "bold", marginRight: "0.8rem" });
        const button = (text, chosen, choice) => press(line, text, { height: "2rem", marginRight: "0.4rem", padding: "0 0.8rem", fontSize: "1rem" }, chosen ? LIT : IDLE, () => choose(choice));
        const no = [];
        for (const t of s.teams) {
            if (t.years) {
                button(t.team + "  \u2715", true, { kind: "supply", team: t.id, years: null });
                for (const y of s.years) button(y + (y === t.years ? " years" : ""), y === t.years, { kind: "supply", team: t.id, years: y });
            } else if (t.wants && !s.full) button(t.team + (t.cost ? "  " + money(t.cost) + " to free them" : ""), false, { kind: "supply", team: t.id, years: s.usual_years });
            else no.push(t);
        }
        label(line, money(s.price) + " a year each, up to " + s.most + " teams", { color: C.dim, marginLeft: "0.6rem" });
        if (no.length) label(box_, no.map((t) => t.team + ": " + (t.wants ? "You can't supply any more" : t.why)).join("  \u00b7  "), { color: C.dim, fontSize: "0.95rem", marginTop: "0.3rem", whiteSpace: "normal" });
    }

    // How every engine did this season
    function season(parent, data) {
        const r = data.programme.report;
        if (!r) { label(panel(parent, true, {}), "The season report starts with your first engine project.", { fontSize: "1.15rem" }); return; }
        const tops = row(parent, { marginBottom: "0.8rem", flexShrink: "0", alignItems: "stretch" });
        const first = panel(tops, true, { flex: "1.2 1 0", minWidth: "0", marginRight: r.highlights.length ? "0.7rem" : "0" }, "0.7rem 1.1rem");
        label(first, r.season + (r.over ? " final report" : " so far"), { fontSize: "1.3rem", fontWeight: "bold" });
        label(first, r.raced + " of " + r.total + " races done", { color: C.dim });
        r.highlights.forEach((h, i) => {
            const card = panel(tops, false, { flex: "1 1 0", minWidth: "0", marginRight: i < r.highlights.length - 1 ? "0.7rem" : "0" }, "0.7rem 1.1rem");
            label(card, h.title, { color: C.dim, whiteSpace: "nowrap" });
            const line = row(card, { justifyContent: "space-between" });
            label(line, h.name, { fontSize: "1.15rem", fontWeight: "bold", whiteSpace: "nowrap", overflow: "hidden" });
            label(line, h.value, { fontSize: "1.15rem", color: h.value.charAt(0) === "-" ? C.down : C.up, marginLeft: "0.5rem" });
        });
        const table = panel(parent, false, { flexShrink: "0", marginBottom: "0.8rem" }, "0.8rem 1.2rem");
        const cols = [["", "3rem"], ["Engine", "1.2 1 0"], ["Start", "5rem"], ["Now", "5rem"], ["Change", "6rem"], ["Places", "6rem"], ["Projects", "6rem"], ["Failures", "6rem"], ["Spent", "7rem"], ["Points", "6rem"], ["Wins", "4.5rem"], ["Raced by", "2.2 1 0"]];
        const cells = (parentRow, values, styles) => values.forEach((text, i) => label(parentRow, String(text), Object.assign(cols[i][1].indexOf(" ") > 0 ? { flex: cols[i][1], minWidth: "0" } : { width: cols[i][1], flexShrink: "0" },
            { whiteSpace: "nowrap", overflow: "hidden", justifyContent: i > 1 && i < 11 ? "flex-end" : "flex-start", paddingLeft: i === 11 ? "1.5rem" : "0" }, styles[i])));
        cells(row(table, { backgroundColor: C.head, height: "2rem", padding: "0 0.9rem", marginBottom: "0.17rem" }), cols.map((c) => c[0]), {});
        for (const m of r.makers) {
            const moved = m.from - m.place;
            cells(row(table, { backgroundColor: C.row, height: "2.1rem", padding: "0 0.9rem", marginBottom: "0.17rem", borderLeft: "0.25rem solid " + m.colour }),
                [m.place, m.name, m.start.toFixed(1), m.end.toFixed(1), m.gain ? signed(m.gain) : "\u2013", moved > 0 ? "Up " + moved : moved < 0 ? "Down " + -moved : "\u2013", m.projects, m.failures, money(m.spent), m.points, m.wins, m.teams.join(", ")],
                { 1: { fontWeight: "bold", color: m.yours ? C.up : C.cream }, 4: { color: m.gain < 0 ? C.down : m.gain > 0 ? C.up : C.dim }, 5: { color: moved < 0 ? C.down : moved > 0 ? C.up : C.dim }, 11: { fontSize: "0.95rem", color: C.dim } });
        }
        if (!r.deals.length) return;
        const deals = panel(parent, false, { flexShrink: "0" }, "0.8rem 1.2rem");
        label(deals, "Who supplies whom in " + (r.season + 1), { fontSize: "1.15rem", fontWeight: "bold", marginBottom: "0.5rem" });
        const grid = row(deals, { flexWrap: "wrap" });
        for (const d of r.deals) {
            const item = row(grid, { width: "25%", height: "2rem", paddingRight: "0.6rem" });
            box(item, { width: "0.3rem", height: "1.3rem", backgroundColor: d.colour, marginRight: "0.5rem", flexShrink: "0" });
            label(item, d.team, { marginRight: "0.5rem", whiteSpace: "nowrap", color: d.yours ? C.up : C.cream });
            label(item, d.next ? d.next + (d.next !== d.now ? " (new)" : "") : "Not signed yet", { color: d.next ? C.dim : C.down, whiteSpace: "nowrap" });
        }
    }

    // ---- the preseason test ----

    // The plan as it's being changed, and the day being played back: these have to outlive a redraw
    let plan = null, planFor = "", sets = null, laps = null, lapsFor = 0, replayDay = 0, replayAt = 0, replaying = null, screen = null;
    const TYRE = { C5: "#ff5b5b", C4: "#ff9d5c", C3: "#ffd23f", C2: "#ffffff", C1: "#aeb6c6" };

    function preseason(parent, data) {
        const t = data.test;
        screen = null;
        notices(parent, data.programme);
        const area = column(parent, { flexShrink: "0" });  // redrawn by itself, so the notices stay
        live = null;
        if (t.live) return liveTest(area);
        if (t.open) { testPlan(area, t); return secrecy(parent, t); }
        if (t.result) { testResult(area, t); return secrecy(parent, t); }
        secrecy(parent, t);
        label(panel(parent, true, { flexShrink: "0" }), "No test was recorded this season. You can plan the next one here from January " + (t.season + 1) + ".", { fontSize: "1.15rem" });
    }

    // How long the other cars stay secret on the game's Car Analysis screen
    function secrecy(parent, t) {
        const line = row(panel(parent, false, { marginTop: "0.8rem", marginBottom: "0.8rem", flexShrink: "0" }, "0.6rem 1.1rem"));
        label(line, "The other teams' cars", { fontWeight: "bold", marginRight: "1.2rem" });
        const names = { race: "Secret until race 1 is over", season: "Secret all season", off: "Always show them" };
        for (const m of t.secret.modes) press(line, names[m.key], { height: "2rem", marginRight: "0.3rem" }, m.key === t.secret.mode ? LIT : IDLE, () => { secretAt = 0; choose({ kind: "secret", mode: m.key }); });
    }

    // Draws part of the page again without moving the list
    function redo(parent, action) {
        const list = overlay && overlay.querySelector("[data-f1mod=body]"), top = list ? list.scrollTop : 0;
        while (parent.firstChild) parent.removeChild(parent.firstChild);
        action();
        if (list) list.scrollTop = top;
    }

    function testPlan(parent, t) {
        const saved = JSON.stringify([t.days, t.sets]);
        if (!plan || planFor !== saved) { [plan, sets] = JSON.parse(saved); planFor = saved; }
        const head = row(panel(parent, true, { marginBottom: "0.8rem", flexShrink: "0" }, "0.8rem 1.2rem"), { justifyContent: "space-between" });
        const top = column(head, { minWidth: "0" }), foot = row(head, { flexShrink: "0", marginLeft: "1.5rem" });  // saving stays in view up here
        label(top, "Preseason test, " + t.dates[0] + " to " + t.dates[1], { fontSize: "1.3rem", fontWeight: "bold" });
        label(top, "Start it whenever you like. You send your car out and give it orders while the clock runs. This plan is for when you let the team run the car.", { color: C.dim, marginTop: "0.2rem", whiteSpace: "normal" });
        const days = row(parent, { alignItems: "stretch", flexShrink: "0" });
        const again = () => refreshPlan(parent, t);
        plan.forEach((d, i) => {
            const card = panel(days, false, { flex: "1 1 0", minWidth: "0", marginRight: i < plan.length - 1 ? "0.8rem" : "0" });
            const title = row(card, { marginBottom: "0.4rem" });
            slashes(title, "1.1rem", C.red);
            heading(title, "Day " + (i + 1), "1.4rem", C.cream);
            ["Morning", "Afternoon"].forEach((half, h) => {
                label(card, half, { color: C.dim, margin: "0.35rem 0 0.2rem 0" });
                for (const p of t.drivers) press(card, p.name + (p.role === "Reserve" ? " (reserve)" : ""), { height: "1.9rem", marginBottom: "0.2rem", justifyContent: "flex-start" }, d.drivers[h] === p.id ? LIT : IDLE, () => { d.drivers[h] = p.id; again(); });
            });
            label(card, d.drivers[0] === d.drivers[1] ? "One driver all day" : "Half a day each", { color: C.up, marginTop: "0.3rem" });
            label(card, "Work on", { color: C.dim, margin: "0.45rem 0 0.2rem 0" });
            const jobs = row(card, {});
            for (const f of t.focus) press(jobs, f.name, { flex: "1 1 0", minWidth: "0", height: "2rem", padding: "0", fontSize: "0.98rem", marginRight: f === t.focus[t.focus.length - 1] ? "0" : "0.25rem" }, d.focus === f.key ? LIT : IDLE, () => { d.focus = f.key; again(); });
            label(card, t.focus.filter((f) => f.key === d.focus)[0].about, { color: C.dim, marginTop: "0.2rem", whiteSpace: "normal" });
            label(card, "Engine power", { color: C.dim, margin: "0.45rem 0 0.2rem 0" });
            const levels = row(card, {});
            t.power.forEach((p, n) => press(levels, p.name, { flex: "1 1 0", minWidth: "0", height: "2rem", padding: "0", fontSize: "0.98rem", marginRight: n < t.power.length - 1 ? "0.25rem" : "0" }, d.power === p.key ? LIT : IDLE, () => { d.power = p.key; again(); }));
            label(card, t.power.filter((p) => p.key === d.power)[0].about || "The usual balance", { color: C.dim, marginTop: "0.25rem", whiteSpace: "nowrap" });
        });
        const mix = sets || t.usual[plan.filter((d) => d.focus === "fast").length], names = Object.keys(mix), left = t.dry - names.reduce((sum, c) => sum + mix[c], 0);
        const tyres = row(panel(parent, false, { marginTop: "0.8rem", flexShrink: "0" }, "0.6rem 1.1rem"), { flexWrap: "wrap" });
        label(tyres, "Tyres", { fontWeight: "bold", marginRight: "1rem" });
        press(tyres, "Team picks", { height: "2rem", marginRight: "0.3rem" }, sets ? IDLE : LIT, () => { sets = null; again(); });
        press(tyres, "I pick", { height: "2rem", marginRight: "1.4rem" }, sets ? LIT : IDLE, () => { sets = sets || Object.assign({}, mix); again(); });
        for (const c of names) {
            label(tyres, c, { color: TYRE[c], fontWeight: "bold", marginRight: "0.4rem" });
            const change = (by) => () => { if (sets[c] + by < 0 || sets[c] + by > t.dry) return; sets[c] += by; again(); };
            if (sets) press(tyres, "\u2212", { width: "2rem", height: "2rem", padding: "0" }, IDLE, change(-1));
            label(tyres, String(mix[c]), { width: "2.2rem", justifyContent: "center", fontWeight: "bold" });
            if (sets) press(tyres, "+", { width: "2rem", height: "2rem", padding: "0" }, IDLE, change(1));
            box(tyres, { width: "1.1rem" });
        }
        label(tyres, left > 0 ? left + " more to pick" : left < 0 ? -left + " too many" : "and 1 set of intermediates", { color: left ? C.down : C.dim });
        const halves = [].concat.apply([], plan.map((d) => d.drivers)), over = t.drivers.filter((p) => halves.filter((h) => h === p.id).length > t.most)[0];
        if (over) { label(foot, over.name + " has more than a day and a half", { color: C.down, fontWeight: "bold" }); return; }
        if (left) { label(foot, "Pick exactly " + t.dry + " dry sets", { color: C.down, fontWeight: "bold" }); return; }
        const go = (what) => () => tellTest({ do: what, days: plan, sets: sets }, (problem) => { while (foot.firstChild) foot.removeChild(foot.firstChild); label(foot, problem, { color: C.down, fontWeight: "bold", whiteSpace: "normal" }); });
        press(foot, "Let the team run it all", { height: "2.6rem", marginRight: "0.6rem" }, IDLE, go("team"));
        press(foot, "Start day 1", { height: "2.6rem", padding: "0 2rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream }, go("start"));
    }

    function refreshPlan(parent, t) {
        redo(parent, () => testPlan(parent, t));
    }

    // ---- the test while it's going on ----

    // The panel keeps the clock and works out the laps. This asks how things stand about once a second and shows it. Each
    // part is only drawn again when it's different, so a button never disappears from under the mouse.
    let live = null, liveAsking = false, liveAsked = 0, liveCall = 0;
    const orders = { driver: null, tyre: "C3", new: true, laps: 10, focus: "reliability", power: "normal", push: "normal" };
    const FOR = { long: "teaches you about the parts on your car", fast: "helps your next car parts", reliability: "makes your engine last longer" };

    function askTest(choice, done) {
        const call = ++liveCall, x = new XMLHttpRequest();
        liveAsking = true;
        liveAsked = Date.now();
        const over = (data) => { if (call === liveCall) { liveAsking = false; done(data); } };
        x.onload = () => { let data = null; try { data = JSON.parse(x.responseText); } catch (e) { /* asked again soon */ } over(data); };
        x.onerror = () => over(null);
        if (choice) {
            x.open("POST", PANEL.replace("engines.json", "live"));
            x.setRequestHeader("Content-Type", "text/plain");
            x.send(JSON.stringify(choice));
        } else {
            x.open("GET", PANEL.replace("engines.json", "live.json") + "?t=" + liveAsked);
            x.send();
        }
    }

    // A button. If the test starts, ends or is thrown away the whole page is different, so it's fetched again.
    function tellTest(choice, failed) {
        const was = live;
        askTest(choice, (data) => {
            if (!overlay || tab !== "PRESEASON") return;
            if (data && data.problem) return failed ? failed(data.problem) : was && was === live && liveProblem(data.problem);
            if (!data) return failed ? failed("Couldn't reach the F1 control panel. Check that it's running.") : was && was === live && liveProblem("Couldn't reach the F1 control panel. Check that it's running.");
            if (!was || was !== live || data.gone) return ask(null, (all, problem) => { if (overlay) draw(all, problem); });
            liveProblem("");
            paintTest(data);
        });
    }

    function liveProblem(text) {
        if (!live) return;
        live.problem.textContent = text;
        live.problem.style.display = text ? "flex" : "none";
    }

    function liveTest(parent) {
        const sides = row(parent, { alignItems: "stretch", flexShrink: "0" });
        const left = panel(sides, false, { flex: "1.35 1 0", minWidth: "0", marginRight: "0.9rem" }, "0.7rem 1.1rem"), right = column(sides, { flex: "1 1 0", minWidth: "0" });
        const now = {}, time = row(left, { marginBottom: "0.4rem" });
        now.time = label(time, "", { fontSize: "2rem", fontWeight: "bold", width: "6.6rem", flexShrink: "0" });
        now.when = label(time, "", { color: C.dim, width: "9.5rem", flexShrink: "0", whiteSpace: "nowrap" });
        now.clock = row(time, { flex: "1 1 0", justifyContent: "flex-end" });
        const track = box(left, { height: "0.3rem", backgroundColor: "rgba(248, 244, 240, 0.12)", marginBottom: "0.4rem", flexShrink: "0" });
        now.done = box(track, { height: "100%", width: "0", backgroundColor: C.up });
        now.news = row(left, { height: "1.9rem", marginBottom: "0.4rem", padding: "0 0.6rem", borderRadius: "0.25rem", flexShrink: "0", overflow: "hidden" });
        now.list = column(left, { minHeight: "29rem" });
        const car = panel(right, true, { marginBottom: "0.7rem" }, "0.7rem 1.1rem");
        now.state = column(car, {});
        now.problem = label(car, "", { display: "none", color: C.down, fontWeight: "bold", whiteSpace: "normal", margin: "0.3rem 0" });
        now.orders = column(car, {});
        now.got = column(panel(right, false, { flex: "1 1 auto" }, "0.7rem 1.1rem"), {});
        live = now;
        askTest(null, paintTest);
    }

    // A button for something that can't be taken back: it has to be pressed twice
    function twice(parent, text, sure, style, action) {
        let asked = false;
        const node = press(parent, text, style, IDLE, () => {
            if (asked) return action();
            asked = true;
            node.textContent = sure;
            setTimeout(() => { asked = false; node.textContent = text; }, 3000);
        });
        return node;
    }

    // Draws a part again, but only if what it shows has changed
    function part(node, shows, paint) {
        const key = JSON.stringify(shows);
        if (node.f1modKey === key) return;
        node.f1modKey = key;
        while (node.firstChild) node.removeChild(node.firstChild);
        paint(node);
    }

    function paintTest(d) {
        if (!live || !d) return;
        if (!d.rows) { if (d.error) { live = null; ask(null, (all, problem) => { if (overlay) draw(all, problem); }); } return; }
        const s = live;
        s.time.textContent = d.clock;
        s.when.textContent = "Day " + d.day + " of " + d.days + ", " + (d.closed ? "over" : d.half.toLowerCase());
        s.done.style.width = (d.part * 100).toFixed(1) + "%";
        part(s.clock, [d.playing, d.speed, d.closed, d.over], (bar) => {
            if (d.closed) return press(bar, d.over ? "See the results" : "Start day " + (d.day + 1), { padding: "0 1.6rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream }, () => tellTest({ do: d.over ? "results" : "next" }));
            press(bar, d.playing ? "Pause" : "Play", { width: "6rem", marginRight: "0.7rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream }, () => tellTest({ do: d.playing ? "pause" : "play" }));
            for (const n of d.speeds) press(bar, n + "x", { padding: "0 0.6rem", marginRight: "0.25rem" }, n === d.speed ? LIT : IDLE, () => tellTest({ do: "speed", speed: n }));
        });
        part(s.news, [d.flag, d.news[0], !d.rows.length], (line) => {
            const last = d.news[0];
            line.style.backgroundColor = d.flag ? C.red : "rgba(0, 0, 0, 0)";
            if (d.flag) label(line, "RED FLAG", { fontWeight: "bold", marginRight: "0.8rem", whiteSpace: "nowrap", flexShrink: "0" });
            if (last) label(line, last.at + "  " + last.team + ", " + last.text, { whiteSpace: "nowrap", overflow: "hidden", color: last.yours && !d.flag ? C.up : C.cream });
            else if (!d.flag) label(line, d.rows.length ? "No problems so far today" : "Nobody has been out yet", { color: C.dim });
        });
        part(s.list, d.rows, (list) => d.rows.forEach((r, i) => {
            const line = row(list, { backgroundColor: r.yours ? C.head : C.row, height: "1.48rem", padding: "0 0.7rem", marginBottom: "0.1rem", borderLeft: "0.25rem solid " + r.colour });
            const put = (text, style) => label(line, text, Object.assign({ fontSize: "0.98rem", whiteSpace: "nowrap", overflow: "hidden", flexShrink: "0" }, style));
            put(String(i + 1), { width: "2rem" });
            put(r.driver, { flex: "1 1 0", minWidth: "0", color: r.yours ? C.up : C.cream });
            put(r.gap || r.time, { width: "6rem", justifyContent: "flex-end", fontWeight: "bold" });
            put(r.tyre, { width: "2.4rem", justifyContent: "center", color: TYRE[r.tyre] || C.dim });
            put(r.laps + " laps", { width: "5rem", justifyContent: "flex-end", color: C.dim });
            put(r.out ? "On track" : "Garage", { width: "5.5rem", justifyContent: "flex-end", color: r.out ? C.up : C.dim });
        }));
        paintCar(s, d);
        part(s.got, [d.gains, d.recent], (node) => {
            label(node, "What you've got so far", { fontSize: "1.15rem", fontWeight: "bold", marginBottom: "0.2rem" });
            for (const g of d.gains) label(node, g, { whiteSpace: "normal", marginTop: "0.15rem", fontSize: "0.98rem" });
            if (d.recent.length) label(node, "Your last runs", { color: C.dim, margin: "0.5rem 0 0.2rem 0" });
            for (const r of d.recent) {
                const line = row(node, { height: "1.5rem" });
                label(line, r.tyre, { color: TYRE[r.tyre], fontWeight: "bold", width: "2.2rem", flexShrink: "0" });
                label(line, r.driver + ", " + r.laps + " laps", { flex: "1 1 0", minWidth: "0", whiteSpace: "nowrap", overflow: "hidden", fontSize: "0.98rem" });
                label(line, "tyres " + r.tyre_left + "%", { whiteSpace: "nowrap", flexShrink: "0", fontSize: "0.98rem", marginRight: "0.8rem" });
                label(line, "best " + r.best, { whiteSpace: "nowrap", flexShrink: "0", fontSize: "0.98rem", color: C.dim });
            }
        });
    }

    function paintCar(s, d) {
        const c = d.car;
        part(s.state, [c, d.hands, d.flag], (node) => {
            const words = { over: "The day is over", track: c.part === "out" ? "On its way out" : c.part === "in" ? "Coming in" : "Lap " + c.lap + " of " + c.of, waiting: "Going out next", repair: "Being fixed until " + c.ready, garage: "In the garage" };
            const line = row(node, { justifyContent: "space-between" });
            label(line, "Your car: " + words[c.state].toLowerCase(), { fontSize: "1.25rem", fontWeight: "bold", whiteSpace: "nowrap" });
            if (c.state === "track") label(line, c.tyre, { color: TYRE[c.tyre], fontWeight: "bold", fontSize: "1.25rem" });
            let more = c.driver;
            if (c.state === "track") more += ", " + c.focus.toLowerCase() + ". Tyres: " + c.tyre_left + "% life left, on lap " + (c.worn + 1) + " of about " + c.life + ".";
            else if (c.state === "waiting") more += d.flag ? " goes when the red flag is over." : c.ready ? " goes when the car is ready, at " + c.ready + "." : " is getting in.";
            else if (c.state === "garage" && c.ready) more += " is back. The car is ready at " + c.ready + ".";
            label(node, more, { color: C.dim, whiteSpace: "normal", marginTop: "0.1rem" });
            if (c.times && c.times.length) label(node, c.times.join("   "), { fontSize: "0.98rem", whiteSpace: "nowrap", overflow: "hidden", marginTop: "0.2rem", color: C.up });
        });
        if (!d.drivers.some((p) => p.id === orders.driver && p.left > 5)) orders.driver = d.drivers.slice().sort((a, b) => (b.left > 5) - (a.left > 5))[0].id;
        const again = () => { s.orders.f1modKey = ""; paintCar(s, d); };
        part(s.orders, [c.state, c.power, c.push, c.coming, d.hands, d.halt, d.closed, d.over, d.drivers.map((p) => Math.ceil(p.left / 5)), d.sets, orders], (node) => {
            const line = (title) => { label(node, title, { color: C.dim, margin: "0.4rem 0 0.15rem 0", fontSize: "0.98rem" }); return row(node, {}); };
            const pick = (at, text, lit, action, last) => press(at, text, { flex: "1 1 0", minWidth: "0", height: "1.9rem", padding: "0", fontSize: "0.98rem", marginRight: last ? "0" : "0.25rem", overflow: "hidden" }, lit ? LIT : IDLE, action);
            const levels = (title, options, now, action) => { const at = line(title); options.forEach((o, i) => pick(at, o.name, o.key === now, () => action(o.key), i === options.length - 1)); };
            if (d.closed) return label(node, d.over ? "All three days are done." : "Everyone goes again tomorrow.", { whiteSpace: "normal", marginTop: "0.4rem" });
            if (!d.hands) {
                label(node, "The team is running your car, following your plan.", { whiteSpace: "normal", margin: "0.5rem 0" });
                press(node, "Take over", { height: "2.4rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream }, () => tellTest({ do: "hands", on: true }));
            } else if (c.state === "track") {
                levels("Engine power", d.power, c.power, (key) => tellTest({ do: "set", power: key }));
                levels("How hard to push", d.push, c.push, (key) => tellTest({ do: "set", push: key }));
                label(node, "Changes count from the next lap.", { color: C.dim, fontSize: "0.92rem", marginTop: "0.2rem" });
                if (c.coming) label(node, "Told to come in", { color: C.up, fontWeight: "bold", marginTop: "0.5rem" });
                else press(node, "Bring it in", { height: "2.4rem", marginTop: "0.5rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream }, () => tellTest({ do: "in" }));
            } else if (c.state === "waiting") {
                press(node, "Keep it in the garage", { height: "2.4rem", marginTop: "0.5rem" }, IDLE, () => tellTest({ do: "hold" }));
            } else {
                const who = line("Driver, and how long they can still have the car"), hours = (m) => Math.floor(m / 60) + "h" + (m % 60 >= 5 ? " " + Math.floor(m % 60 / 5) * 5 + "m" : "");
                d.drivers.forEach((p, i) => pick(who, p.name.split(" ").pop() + (d.drivers.length > 1 ? "  " + hours(p.left) : ""), p.id === orders.driver, () => { orders.driver = p.id; again(); }, i === d.drivers.length - 1));
                const kinds = Object.keys(d.sets), count = (k) => orders.new ? d.sets[k].new : d.sets[k].used;
                const tyres = line("Tyres: sets left, and how much life they have");
                kinds.forEach((k) => pick(tyres, k + "  " + count(k), k === orders.tyre, () => { orders.tyre = k; again(); }));
                pick(tyres, "New", orders.new, () => { orders.new = true; again(); });
                pick(tyres, "Used", !orders.new, () => { orders.new = false; again(); }, true);
                const old = d.sets[orders.tyre].worn, under = row(node, { marginTop: "0.1rem" });
                const small = (text, lit, last) => label(under, text, { flex: "1 1 0", minWidth: "0", justifyContent: "center", fontSize: "0.92rem", marginRight: last ? "0" : "0.25rem", color: lit ? C.cream : C.dim });
                kinds.forEach((k) => small(!count(k) ? "-" : orders.new ? "100%" : d.sets[k].worn[0].left + "%", k === orders.tyre));
                small("");
                small("", false, true);
                if (!orders.new && old.length) label(node, "Life left in your used " + orders.tyre + " sets: " + old.slice(0, 5).map((o) => o.left + "%" + (o.ok ? "" : " (too worn)")).join(", ") + (old.length > 5 ? " and " + (old.length - 5) + " more" : "") + "." + (count(orders.tyre) && old.length > 1 ? " The best one goes on." : ""), { color: C.dim, fontSize: "0.92rem", whiteSpace: "normal", marginTop: "0.1rem" });
                const best = orders.new ? d.sets[orders.tyre].life - 2 : d.sets[orders.tyre].best, far = line("Fuel, in laps at speed");
                const change = (by) => () => { orders.laps = Math.max(1, Math.min(d.fuel.most, orders.laps + by)); again(); }, left = count(orders.tyre), tooMuch = left > 0 && orders.laps > best;
                pick(far, "\u2212 5", false, change(-5));
                pick(far, "\u2212 1", false, change(-1));
                label(far, orders.laps + (orders.laps === 1 ? " lap, " : " laps, ") + Math.round((orders.laps + d.fuel.spare) * d.fuel.kg) + " kg", { flex: "2 1 0", minWidth: "0", justifyContent: "center", fontWeight: "bold", whiteSpace: "nowrap", color: tooMuch ? C.down : C.cream });
                pick(far, "+ 1", false, change(1));
                pick(far, "+ 5", false, change(5));
                pick(far, "Max " + (left ? best : 0), left > 0 && orders.laps === best, () => { if (left) orders.laps = best; again(); }, true);
                label(node, !left ? "" : tooMuch ? "Too much fuel: these " + orders.tyre + " tyres only last " + best + " laps." : "These " + orders.tyre + " tyres last up to " + best + " laps. Less fuel is quicker.", { color: tooMuch ? C.down : C.dim, fontSize: "0.92rem", marginTop: "0.15rem" });
                levels("Work on", d.focus, orders.focus, (key) => { orders.focus = key; again(); });
                label(node, "Every lap " + FOR[orders.focus] + ".", { color: C.dim, fontSize: "0.92rem", marginTop: "0.15rem" });
                levels("Engine power", d.power, orders.power, (key) => { orders.power = key; again(); });
                levels("How hard to push", d.push, orders.push, (key) => { orders.push = key; again(); });
                if (tooMuch) label(node, "Take fuel out to send the car", { color: C.down, fontWeight: "bold", height: "2.4rem", marginTop: "0.6rem", alignItems: "center" });
                else if (left) press(node, "Send it out", { height: "2.4rem", marginTop: "0.6rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream }, () => tellTest(Object.assign({ do: "send" }, orders)));
                else label(node, "No " + (orders.new ? "new" : "used") + " " + orders.tyre + " sets to use", { color: C.down, fontWeight: "bold", height: "2.4rem", marginTop: "0.6rem", alignItems: "center" });
            }
            const foot = row(node, { marginTop: "0.5rem" }), small = { height: "1.9rem", fontSize: "0.92rem", flex: "1 1 0", minWidth: "0", padding: "0" };
            if (d.hands) {
                press(foot, d.halt ? "Pauses when it's back" : "Doesn't pause", Object.assign({ marginRight: "0.25rem" }, small), IDLE, () => tellTest({ do: "halt", on: !d.halt }));
                press(foot, "Team runs the car", Object.assign({ marginRight: "0.25rem" }, small), IDLE, () => tellTest({ do: "hands", on: false }));
            }
            twice(foot, "Skip to 19:00", "Sure? Press again", small, () => tellTest({ do: "day" }));
        });
    }

    setInterval(() => {
        if (!live || !overlay || tab !== "PRESEASON" || Date.now() - liveAsked < (liveAsking ? 5000 : 700)) return;
        const was = live;
        askTest(null, (data) => { if (was === live) paintTest(data); });
    }, 100);

    const lapTime = (ms) => ms ? Math.floor(ms / 60000) + ":" + ("0" + (ms % 60000 / 1000).toFixed(3)).slice(-6) : "No time";
    function testClock(t) {
        const half = t < laps.half ? 0 : 1, minutes = Math.floor((t - half * laps.half) / 60);
        return (laps.clock[half] + Math.floor(minutes / 60)) + ":" + ("0" + minutes % 60).slice(-2);
    }

    // Where everyone stands at a moment of the day
    function standing(day, t) {
        const rows = {};
        for (const [team, driver, tyre, start, times, back] of day.runs) {
            if (start > t) break;  // they are in order
            const r = rows[driver] = rows[driver] || { driver: driver, team: team, best: 0, tyre: "", laps: 0, out: false };
            let at = start, done = 0;
            for (const ms of times) {
                at += ms / 1000;
                if (at > t) break;
                done++;
                if (done > 1 && (done < times.length || !back) && (!r.best || ms < r.best)) { r.best = ms; r.tyre = tyre; }
            }
            r.laps += done;
            if (done < times.length) r.out = true;
        }
        return Object.keys(rows).map((k) => rows[k]).sort((a, b) => (a.best || 1e9) - (b.best || 1e9) || b.laps - a.laps);
    }

    function testResult(parent, t) {
        const sides = row(parent, { alignItems: "stretch", flexShrink: "0" });
        const left = panel(sides, false, { flex: "1.6 1 0", minWidth: "0", marginRight: "0.9rem" }, "0.8rem 1.1rem");
        const bar = row(left, { marginBottom: "0.5rem" }), list = column(left, {}), days = [];
        const play = press(bar, "Watch", { width: "7rem", marginRight: "0.5rem", fontWeight: "bold" }, { backgroundColor: C.red, color: C.cream }, () => {
            if (replaying) stopReplay(); else startReplay();
        });
        t.result.days.forEach((d, i) => days.push(press(bar, "Day " + (i + 1), { marginRight: "0.4rem" }, i === replayDay ? LIT : IDLE, () => { stopReplay(); replayDay = i; replayAt = 0; redrawTest(parent, t); })));
        press(bar, "Skip to the end", { marginRight: "0.9rem" }, IDLE, () => { stopReplay(); replayAt = laps ? laps.half * 2 : 0; paintReplay(); });
        const time = label(bar, "", { fontSize: "1.5rem", fontWeight: "bold", width: "5rem" }), news = label(bar, "", { fontSize: "0.98rem", whiteSpace: "nowrap", overflow: "hidden", flex: "1 1 0", minWidth: "0" });
        const track = box(left, { height: "0.3rem", backgroundColor: "rgba(248, 244, 240, 0.12)", marginBottom: "0.5rem" });
        left.insertBefore(track, list);
        screen = { list: list, time: time, news: news, play: play, done: box(track, { height: "100%", width: "0", backgroundColor: C.up }) };

        const right = column(sides, { flex: "1 1 0", minWidth: "0" });
        const got = panel(right, true, { marginBottom: "0.7rem" }, "0.8rem 1.1rem");
        label(got, t.result.season + " test: what you got", { fontSize: "1.2rem", fontWeight: "bold", marginBottom: "0.3rem" });
        for (const g of t.result.gains) label(got, g, { whiteSpace: "normal", marginTop: "0.2rem" });
        if (t.fresh) label(got, t.state === "due" ? "It goes in when you close the game." : "It goes in when you close the game after " + t.dates[1] + ".", { color: C.up, marginTop: "0.4rem", whiteSpace: "normal" });
        if (t.again) twice(got, "Run the test again", "Sure? This one is lost", { height: "2rem", marginTop: "0.6rem", alignSelf: "flex-start" }, () => tellTest({ do: "again" }));
        const own = t.result.tyres.filter((x) => x.yours)[0];
        if (own) {
            const sets = panel(right, false, { marginBottom: "0.7rem" }, "0.6rem 1.1rem"), kinds = row(sets, {});
            label(kinds, "35 tyre sets", { fontWeight: "bold", marginRight: "1rem", whiteSpace: "nowrap" });
            for (const c of ["C1", "C2", "C3", "C4", "C5"]) { label(kinds, c, { color: TYRE[c], fontWeight: "bold", marginRight: "0.3rem" }); label(kinds, String(own.ordered[c]), { marginRight: "0.9rem" }); }
            label(sets, "New sets, morning and afternoon: " + own.new.map((d, i) => "day " + (i + 1) + ": " + d[0] + " and " + d[1]).join(", ") + ". Not used: " + own.left + ".", { color: C.dim, fontSize: "0.98rem", marginTop: "0.2rem", whiteSpace: "normal" });
        }
        const pace = panel(right, false, { flex: "1 1 auto" }, "0.8rem 1.1rem");
        label(pace, "How the cars look", { fontSize: "1.2rem", fontWeight: "bold" });
        label(pace, "Only from the test. Teams can hide how fast they are.", { color: C.dim, margin: "0.1rem 0 0.4rem 0", whiteSpace: "normal" });
        const gap = (n) => n === null ? "\u2013" : n ? "+" + n.toFixed(2) + "s" : "Best", narrow = { width: "4.6rem", flexShrink: "0", justifyContent: "flex-end", fontSize: "0.98rem" };
        const names = row(pace, { height: "1.5rem", padding: "0 0.7rem" });
        label(names, "", { flex: "1 1 0" });
        for (const n of ["Race", "One lap"]) label(names, n, Object.assign({}, narrow, { color: C.dim }));
        t.result.looks.forEach((r, i) => {
            const line = row(pace, { backgroundColor: C.row, height: "1.75rem", padding: "0 0.7rem", marginBottom: "0.15rem", borderLeft: "0.25rem solid " + r.colour });
            label(line, String(i + 1), { width: "2rem", flexShrink: "0" });
            label(line, r.name, { flex: "1 1 0", minWidth: "0", whiteSpace: "nowrap", overflow: "hidden", color: r.yours ? C.up : C.cream });
            label(line, r.place, { color: C.dim, fontSize: "0.98rem", whiteSpace: "nowrap", flexShrink: "0" });
            label(line, gap(r.race), narrow);
            label(line, gap(r.lap), narrow);
        });
        const did = panel(parent, false, { flexShrink: "0", marginTop: "0.8rem" }, "0.8rem 1.1rem");
        label(did, "What every team did", { fontSize: "1.2rem", fontWeight: "bold", marginBottom: "0.4rem" });
        for (const x of t.result.teams) {
            const line = row(did, { backgroundColor: C.row, padding: "0.35rem 0.7rem", marginBottom: "0.15rem", borderLeft: "0.25rem solid " + x.colour });
            label(line, x.name, { width: "15rem", flexShrink: "0", whiteSpace: "nowrap", overflow: "hidden", color: x.yours ? C.up : C.cream });
            for (const d of x.days) {
                const cell = column(line, { flex: "1 1 0", minWidth: "0", marginRight: "0.8rem" });
                label(cell, d.focus + (d.power ? ", " + d.power.toLowerCase() + " power" : "") + ": " + d.drivers.join(", then ") + (d.drivers.length === 1 ? " all day" : ""), { fontSize: "0.98rem", whiteSpace: "nowrap", overflow: "hidden" });
                if (d.why) label(cell, d.why, { fontSize: "0.9rem", color: C.dim, whiteSpace: "nowrap", overflow: "hidden" });
            }
        }
        if (lapsFor !== t.result.season) { laps = null; replayAt = 0; fetchLaps(t.result.season); }
        paintReplay();
    }

    function redrawTest(parent, t) {
        redo(parent, () => testResult(parent, t));
    }

    function fetchLaps(season) {
        lapsFor = season;
        const x = new XMLHttpRequest();
        x.onload = () => {
            try { const got = JSON.parse(x.responseText); if (got.days) laps = got; } catch (e) { /* the button does nothing until they're here */ }
            if (!laps) lapsFor = 0; else replayAt = laps.half * 2;
            paintReplay();
        };
        x.onerror = () => { lapsFor = 0; };
        x.open("GET", PANEL.replace("engines.json", "preseason.json") + "?season=" + season);
        x.send();
    }

    function stopReplay() {
        if (replaying) clearInterval(replaying);
        replaying = null;
        if (screen) screen.play.textContent = "Watch";
    }

    function startReplay() {
        if (!laps) return;
        if (replayAt >= laps.half * 2) replayAt = 0;
        replaying = setInterval(() => {
            if (!overlay || tab !== "PRESEASON") { stopReplay(); return; }
            replayAt = Math.min(laps.half * 2, replayAt + laps.half * 2 / 240);  // the day takes a minute
            paintReplay();
            if (replayAt >= laps.half * 2) stopReplay();
        }, 250);
        paintReplay();
    }

    function paintReplay() {
        if (!screen) return;
        const s = screen;
        if (!laps) { s.news.textContent = "Loading\u2026"; return; }
        const day = laps.days[replayDay], rows = standing(day, replayAt >= laps.half * 2 ? Infinity : replayAt), best = rows.length ? rows[0].best : 0;
        const flag = day.flags.some((f) => replayAt >= f[0] && replayAt < f[1]), last = day.events.filter((e) => e[0] <= replayAt && replayAt - e[0] < 1500).pop();
        s.play.textContent = replaying ? "Pause" : "Watch";
        s.time.textContent = testClock(replayAt);
        s.news.textContent = (flag ? "RED FLAG  " : "") + (last ? laps.teams[last[1]].name + ": " + last[3].toLowerCase() : "");
        s.news.style.color = flag ? C.down : C.cream;
        s.done.style.width = (replayAt / laps.half / 2 * 100).toFixed(1) + "%";
        while (s.list.firstChild) s.list.removeChild(s.list.firstChild);
        rows.forEach((r, i) => {
            const team = laps.teams[r.team], mine = r.team === laps.mine;
            const line = row(s.list, { backgroundColor: mine ? C.head : C.row, height: "1.48rem", padding: "0 0.7rem", marginBottom: "0.1rem", borderLeft: "0.25rem solid " + team.colour, opacity: r.out || mine || !replaying ? "1" : "0.7" });
            const small = { fontSize: "0.98rem", whiteSpace: "nowrap", overflow: "hidden", flexShrink: "0" }, put = (text, style) => label(line, text, Object.assign({}, small, style));
            put(String(i + 1), { width: "2rem" });
            put(laps.drivers[r.driver], { flex: "1 1 0", minWidth: "0", color: mine ? C.up : C.cream });
            put(i && r.best ? "+" + ((r.best - best) / 1000).toFixed(3) : lapTime(r.best), { width: "6rem", justifyContent: "flex-end", fontWeight: "bold" });
            put(r.tyre, { width: "2.4rem", justifyContent: "center", color: TYRE[r.tyre] || C.dim });
            put(r.laps + " laps", { width: "5rem", justifyContent: "flex-end", color: C.dim });
            put(r.out ? "On track" : "Garage", { width: "5.5rem", justifyContent: "flex-end", color: r.out ? C.up : C.dim });
        });
    }

    function development(parent, data) {
        const p = data.programme, mine = p.everyone.filter((m) => m.yours)[0], colour = (data.makers.filter((m) => m.yours)[0] || { colour: C.red }).colour;
        notices(parent, p);
        if (!mine) {
            const note = panel(parent, true, { marginBottom: "1rem" });
            label(note, "You're a customer team, so your supplier develops this engine. You get its upgrades one race after its own team.", { fontSize: "1.15rem" });
        } else {
            if (!p.targets.some((t) => t.key === target)) target = (p.targets.filter((t) => !t.closed)[0] || p.targets[0]).key;
            const own = p.own.mine;
            if (own) {  // it isn't racing yet
                const note = panel(parent, true, { marginBottom: "0.7rem", flexShrink: "0" }, "0.8rem 1.2rem");
                const line = row(note, { justifyContent: "space-between" });
                label(line, own.name + " is in development" + (own.debut ? " and races in " + own.debut : ". It races when the next overhaul comes"), { fontSize: "1.15rem", color: C.up });
                label(line, "Factory  " + money(own.paid) + " of " + money(own.total), { fontSize: "1.15rem" });
                if (own.partner) label(line, own.partner + " money left  " + money(own.partner_left) + " of " + money(own.partner_pays), { fontSize: "1.15rem" });
            }
            const where = p.targets.filter((t) => t.key === target)[0], big = (n) => String(n).replace(/(\d)(\d{3})$/, "$1,$2");
            const bar = panel(parent, false, { marginBottom: "0.7rem", flexShrink: "0" });
            const top = row(bar, { justifyContent: "space-between", marginBottom: "0.5rem" });
            label(top, "Engine cost cap " + p.season + ":  " + money(mine.spent) + " of " + money(p.cap), { fontSize: "1.15rem" });
            if (!where.closed) label(top, "Test hours:  engine " + big(where.parts[0].bench[0]) + " of " + big(where.parts[0].bench[1]) + "  \u00b7  ERS " + big(where.parts[1].bench[0]) + " of " + big(where.parts[1].bench[1]), { fontSize: "1.15rem" });
            if (where.key === "regs") label(top, "Upgrades:  no limit", { fontSize: "1.15rem" });
            else if (!p.locked) label(top, "Upgrades used:  " + mine.used + " of " + mine.allowed + (mine.behind ? "  (" + mine.behind.toFixed(1) + "% behind the best)" : "  (best engine)"), { fontSize: "1.15rem" });
            label(top, "Team balance  " + money(p.balance), { fontSize: "1.15rem", color: p.balance < 0 ? C.down : C.cream });
            meter(bar, p.cap ? mine.spent / p.cap : 1, mine.spent > p.cap ? C.down : colour, { width: "100%" });

            const pickers = row(parent, { marginBottom: "0.5rem", flexShrink: "0" });
            for (const t of p.targets) {
                const busy = t.parts.filter((part) => part.project).length;
                press(pickers, t.label + (busy ? "  \u00b7  " + busy + " running" : ""), { marginRight: "0.3rem", padding: "0 1.2rem" }, t.key === target ? LIT : IDLE, () => { target = t.key; draw(data); });
            }
            behindEngine(pickers, p);
            if (where.closed) {
                const note = panel(parent, false, { marginBottom: "0.9rem", flexShrink: "0" });
                label(note, where.closed + ".", { fontSize: "1.15rem" });
            } else {
                const cards = row(parent, { alignItems: "stretch", marginBottom: "0.9rem", flexShrink: "0" });
                where.parts.forEach((part, i) => {
                    const card = panel(cards, false, { flex: "1 1 0", minWidth: "0", marginRight: i < where.parts.length - 1 ? "1.1rem" : "0" });
                    const title = row(card);
                    slashes(title, "1.1rem", colour);
                    heading(title, part.label, "1.4rem", C.cream);
                    if (part.project) running(card, part, colour); else chooser(card, title, part, p, data, where);
                });
            }
        }
        const crowded = p.everyone.length > 6;
        const table = panel(parent, false, { flexShrink: "0" }, crowded ? "0.3rem 1.2rem" : "1.2rem");
        const cols = [p.everyone.some((m) => m.name.length > 13) ? "11.5rem" : "8rem", "auto", "auto", "6.5rem", "5.5rem", "6.5rem", "9rem", "9rem"];
        const cell = (line, i, text, style) => label(line, text, Object.assign({ width: cols[i], flex: cols[i] === "auto" ? (i === 1 ? "1.3 1 0" : "1 1 0") : "0 0 auto", minWidth: "0", whiteSpace: "nowrap", overflow: "hidden", marginRight: i === 1 ? "0.8rem" : "0" }, style));
        const end = { justifyContent: "flex-end" };
        const top = row(table, { backgroundColor: C.head, height: crowded ? "1.5rem" : "2rem", padding: "0 0.9rem", marginBottom: "0.17rem" });
        ["Manufacturer", "Working on", "Latest result", "Top speed", "Cooling", "Upgrades", p.overhaul ? p.overhaul + " research" : "", "Spent in " + p.season].forEach((text, i) => cell(top, i, text, i > 2 ? end : {}));
        for (const m of p.everyone) {
            const line = row(table, { backgroundColor: C.row, height: crowded ? "1.2rem" : p.everyone.length > 4 ? "1.75rem" : "2.2rem", padding: "0 0.9rem", marginBottom: "0.17rem" });
            cell(line, 0, m.name, { fontWeight: "bold", color: m.yours ? C.up : C.cream });
            cell(line, 1, m.running.join(", ") || (m.yours ? "Nothing yet" : p.on && !p.waiting.length ? "Nothing" : "Starts when you close the game"), { color: m.running.length ? C.cream : C.dim, fontSize: "1rem" });
            const l = m.latest[0];
            cell(line, 2, l ? l.key + " " + (l.change ? signed(l.change) + l.unit : "no gain") + ", " + l.date : "\u2013", { fontSize: "1rem" });
            cell(line, 3, m.building ? "\u2013" : signed(m.top_speed) + " kph", Object.assign({ color: m.top_speed < 0 ? C.down : C.up }, end));
            cell(line, 4, m.building ? "\u2013" : signed(m.cooling) + "%", Object.assign({ color: m.cooling < 0 ? C.down : C.up }, end));
            cell(line, 5, m.building ? "Building" : p.locked ? "Frozen" : m.used + " of " + m.allowed, end);
            cell(line, 6, m.research === null ? "" : m.research + "%", end);
            cell(line, 7, money(m.spent), end);
        }
    }

    function rules(parent, data) {
        const p = data.programme;
        notices(parent, p);
        nextEngine(parent, p, data);
        customers(parent, p);
        const sides = row(parent, { alignItems: "stretch", flexShrink: "0" });
        const left = panel(sides, false, { flex: "1 1 0", minWidth: "0", marginRight: "1.1rem" });
        const title = row(left, { marginBottom: "0.9rem" });
        slashes(title, "1.1rem", C.red);
        heading(title, "Engine rules by season", "1.4rem", C.cream);
        for (const r of p.calendar) {
            const line = column(left, { backgroundColor: C.row, padding: "0.6rem 0.9rem", marginBottom: "0.25rem" });
            const top = row(line, { height: "2.2rem" });
            label(top, String(r.season), { width: "4.5rem", fontSize: "1.3rem", fontWeight: "bold", flexShrink: "0" });
            const strong = r.rule === "overhaul";
            label(top, r.label + (r.focus_label ? ": " + r.focus_label : ""), { fontSize: "1.2rem", color: r.label === "Not decided" ? C.dim : strong ? C.up : C.cream });
            box(top, { flex: "1 1 auto" });
            label(top, r.state, { color: r.choose || r.announce ? C.up : C.dim, fontSize: "1rem" });
            const options = () => row(line, { flexWrap: "wrap", marginTop: "0.4rem", marginLeft: "4.5rem" });
            const option = (parentRow, text, chosen, choice) => press(parentRow, text, { marginRight: "0.4rem", marginBottom: "0.3rem", padding: "0 0.8rem", fontSize: "1rem" }, chosen ? LIT : IDLE, () => { if (!chosen) choose(choice); });
            if (r.choose) {
                const set = options();
                option(set, "No change", r.rule === "same", { kind: "rule", season: r.season, rule: "same" });
                for (const f of p.focus) option(set, "Minor: " + f.label, r.rule === "minor" && r.focus === f.key, { kind: "rule", season: r.season, rule: "minor", focus: f.key });
                option(set, "Freeze", r.rule === "freeze", { kind: "rule", season: r.season, rule: "freeze" });
            }
            if (r.announce) {
                const set = options();
                for (const f of p.focus) option(set, "Overhaul: " + f.label, strong && r.focus === f.key, { kind: "announce", season: r.season, focus: f.key });
                if (strong) option(set, "Call it off", false, { kind: "announce", season: r.season, focus: null });
            }
            for (const m of r.moves) {  // carmakers coming and going, which the FIA can stop
                const ask = row(line, { margin: "0.5rem 0 0.2rem 4.5rem" });
                label(ask, m.text + ".", { flex: "1 1 0", minWidth: "0", whiteSpace: "normal", marginRight: "0.8rem" });
                option(ask, "Allow", m.allowed, { kind: "move", move: m.id, allowed: true });
                option(ask, "Block", !m.allowed, { kind: "move", move: m.id, allowed: false });
            }
        }
        const right = column(sides, { width: "31rem", flexShrink: "0" });
        const cap = panel(right, false, { marginBottom: "1.1rem" });
        const capTitle = row(cap, { marginBottom: "0.8rem" });
        slashes(capTitle, "1.1rem", C.red);
        heading(capTitle, "Engine cost cap", "1.4rem", C.cream);
        const set = row(cap, { justifyContent: "space-between" });
        const move = (by) => () => choose({ kind: "cap", value: Math.max(p.cap_limits[0], Math.min(p.cap_limits[1], p.cap + by)) });
        press(set, "\u2212 $5M", { width: "6rem" }, IDLE, move(-CAP_STEP));
        label(set, money(p.cap), { fontSize: "1.7rem", fontWeight: "bold" });
        press(set, "+ $5M", { width: "6rem" }, IDLE, move(CAP_STEP));
        label(cap, "The most each manufacturer can spend on engine projects in a season." + (p.cap_real ? " This is the real one" + (p.cap_next !== p.cap ? ", and it goes " + (p.cap_next > p.cap ? "up" : "down") + " to " + money(p.cap_next) + " next season." : ".") : ""), { color: C.dim, marginTop: "0.8rem" });
        const bench = panel(right, false, { marginBottom: "1.1rem" });
        const benchTitle = row(bench, { marginBottom: "0.8rem" });
        slashes(benchTitle, "1.1rem", C.red);
        heading(benchTitle, "Test hours a year", "1.4rem", C.cream);
        const big = (n) => String(n).replace(/(\d)(\d{3})$/, "$1,$2");
        for (const [text, h] of [["New engine, 2 years before", p.bench.build_up], ["Its first season", p.bench.first_year], ["Seasons after that", p.bench.later]]) {
            const line = row(bench, { justifyContent: "space-between", marginBottom: "0.25rem" });
            label(line, text);
            label(line, big(h[0]) + "  \u00b7  ERS " + big(h[1]), { fontWeight: "bold" });
        }
        label(bench, "New engines have no upgrade limit, but the cost cap is lower while they're built.", { color: C.dim, marginTop: "0.5rem" });
        const help = panel(right, false, { flex: "1 1 auto" });
        for (const e of p.rules) {
            label(help, e.label, { fontWeight: "bold" });
            label(help, e.help + ".", { color: C.dim, marginBottom: "0.35rem" });
        }
        label(help, "Overhauls need 4 years between them and 2 years' notice.", { color: C.dim });
    }

    let looking = null;  // the car rules being looked at, before they're set
    let first = null;  // the first of two changes for the teams to vote on

    // One change and what every team loses with it, in steps of 5%
    function lossLines(parent, lines, limits, changed) {
        lines.forEach((l, i) => {
            const line = row(parent, { backgroundColor: C.row, height: "2.7rem", padding: "0 0.5rem 0 0.9rem", marginBottom: "0.25rem" });
            label(line, l.label, { flex: "1 1 0", minWidth: "0", fontSize: "1.05rem" });
            const step = (by) => () => changed(lines.map((o, at) => [o.part, o.stat, at === i ? Math.max(limits[0], Math.min(limits[1], Math.round(o.loss + by))) : o.loss]));
            press(line, "\u2212 5", { width: "3rem", height: "2rem", padding: "0" }, IDLE, step(-5));
            label(line, Math.round(l.loss) + "%", { width: "3.6rem", justifyContent: "center", textAlign: "center", fontSize: "1.2rem", fontWeight: "bold", color: l.loss === l.usual ? C.cream : C.up });
            press(line, "+ 5", { width: "3rem", height: "2rem", padding: "0" }, IDLE, step(5));
        });
    }

    // What the teams vote on next April: the game's pick, or two changes chosen here
    function ballot(parent, r, data) {
        const v = r.vote;
        const card = panel(parent, false, { marginTop: "1.1rem", flexShrink: "0" });
        const title = row(card, { marginBottom: "0.6rem" });
        slashes(title, "1.1rem", C.red);
        heading(title, "The " + v.year + " vote, for " + v.season, "1.4rem", C.cream);
        const send = (pair, losses) => { first = null; choose({ kind: "ballot", season: v.season, pair: pair, losses: losses }); };
        if (first !== null) {
            const line = row(card, {});
            label(line, first.name + ", and one more " + (first.big ? "big" : "small") + " change. Look at it above, then put it to the vote.", { color: C.up, marginRight: "0.8rem" });
            press(line, "Never mind", {}, IDLE, () => { first = null; draw(data); });
            return;
        }
        if (!v.pair.length) {
            label(card, "The game picks two changes and the teams vote. To pick them yourself, look at a change above and put it to the vote.", { color: C.dim });
            label(card, "It's usually between two " + (v.usually_big ? "big" : "small") + " changes in " + v.year + ", so others might not come up.", { color: C.dim });
            return;
        }
        const every = (group, losses) => [].concat.apply([], v.pair.map((o) => (o.group === group ? losses : o.lines.map((l) => [l.part, l.stat, l.loss])).map((l) => [o.group].concat(l))));
        const two = row(card, { alignItems: "flex-start" });
        v.pair.forEach((o, i) => {
            const side = column(two, { flex: "1 1 0", minWidth: "0", marginRight: i ? "0" : "1.1rem" });
            label(side, o.name, { fontSize: "1.2rem", fontWeight: "bold", marginBottom: "0.4rem" });
            lossLines(side, o.lines, r.limits, (losses) => send(v.pair.map((x) => x.group), every(o.group, losses)));
        });
        const under = row(card, { marginTop: "0.6rem", justifyContent: "space-between" });
        label(under, v.pair[0].big !== v.usually_big ? "It's usually between two " + (v.usually_big ? "big" : "small") + " changes in " + v.year + ", so these might not come up." : v.open ? "The teams are voting on these now." : "The teams will choose one of these in April.", { color: v.pair[0].big !== v.usually_big ? C.down : C.dim });
        press(under, "Let the game pick", {}, IDLE, () => send(null, null));
    }

    // Next season's car rules: pick one of the game's own changes, and how much every team loses
    function carRules(parent, data) {
        const p = data.programme, r = p.car_rules;
        notices(parent, p);
        if (!r || r.missed) { label(panel(parent, true), r ? "There was no vote this year, so the cars carry over into " + r.season + ". You can choose again next season." : "This career has no car rules to choose."); return; }
        const found = (group) => r.options.filter((o) => o.group === group)[0];
        const current = r.chosen === null ? "vote" : r.chosen;
        const at = looking === null ? current : looking;
        const sides = row(parent, { alignItems: "stretch", flexShrink: "0" });
        const left = panel(sides, false, { flex: "1 1 0", minWidth: "0", marginRight: "1.1rem" });
        const title = row(left, { marginBottom: "0.6rem" });
        slashes(title, "1.1rem", C.red);
        heading(title, "Car rules for " + r.season, "1.4rem", C.cream);
        const now = r.chosen !== null ? "You chose: " + found(r.chosen).name + (r.held ? "" : ", after the April vote") : r.held ? "The teams voted: " + r.voted_name : "The teams vote in April, unless you decide";
        label(left, now, { color: C.up, marginBottom: "0.8rem" });
        const choices = (name, list) => {
            if (name) label(left, name, { fontWeight: "bold", margin: "0.5rem 0 0.4rem 0" });
            const set = row(left, { flexWrap: "wrap" });
            for (const [key, text] of list) press(set, text, { height: "2.3rem", marginRight: "0.4rem", marginBottom: "0.4rem", padding: "0 0.9rem", fontSize: "1.05rem" }, key === at ? LIT : IDLE, () => { looking = key; draw(data); });
        };
        const named = (big) => r.options.filter((o) => o.lines.length && o.big === big).map((o) => [o.group, o.name]);
        choices("", [["vote", "Let the teams vote"], [0, "No change"]]);
        choices("Small changes", named(false));
        choices("Big changes", named(true));
        label(left, "Each change makes every team lose part of what they know, so next season's parts start lower.", { color: C.dim, marginTop: "0.6rem", whiteSpace: "normal" });

        const right = panel(sides, false, { width: "31rem", flexShrink: "0" });
        const option = at === "vote" ? null : found(at);
        const rightTitle = row(right, { marginBottom: "0.8rem" });
        slashes(rightTitle, "1.1rem", C.red);
        heading(rightTitle, option ? option.name : "The teams decide", "1.4rem", C.cream);
        const send = (losses) => { looking = null; choose({ kind: "cars", season: r.season, group: at === "vote" ? null : at, losses: losses }); };
        if (!option) label(right, r.held ? "They voted for " + r.voted_name + "." : "Two changes go to the vote in April.", { color: C.dim, whiteSpace: "normal" });
        else if (!option.lines.length) label(right, "Nobody loses anything, so the cars carry over.", { color: C.dim, whiteSpace: "normal" });
        else label(right, "What every team loses", { color: C.dim, marginBottom: "0.5rem" });
        const numbers = option ? option.lines.map((l) => [l.part, l.stat, l.loss]) : null;
        if (option) lossLines(right, option.lines, r.limits, send);
        const chosen = at === current;
        box(right, { flex: "1 1 auto" });
        if (chosen) label(right, option ? "This is your choice." : "This is how it is now.", { color: C.up, marginTop: "0.8rem" });
        else press(right, option ? "Choose this for " + r.season : "Let them vote", { marginTop: "0.8rem", height: "2.6rem", fontWeight: "bold", justifyContent: "center" }, { backgroundColor: C.red, color: C.cream }, () => send(numbers));
        if (option && option.lines.length && r.vote) {
            const other = first && first.group !== option.group;
            if (other && first.big !== option.big) label(right, "The other one has to be a " + (first.big ? "big" : "small") + " change too.", { color: C.down, marginTop: "0.5rem" });
            else press(right, first && !other ? "Now pick the other one" : "Put it to the vote for " + r.vote.season, { marginTop: "0.5rem", height: "2.4rem" }, IDLE, () => {
                if (first && !other) return;
                if (!other) { first = option; draw(data); return; }
                const pair = [first.group, option.group];
                first = null;
                choose({ kind: "ballot", season: r.vote.season, pair: pair, losses: null });
            });
        }
        if (r.vote) ballot(parent, r, data);
    }

    function draw(data, problem) {
        shown = data ? JSON.stringify(data) : "";
        while (overlay.firstChild) overlay.removeChild(overlay.firstChild);
        if (!backdrop) for (const at of ["18%", "42%", "66%", "90%"]) {  // the faint panel lines of the game's menu background
            box(overlay, { position: "absolute", left: at, top: "0", width: "0.06rem", height: "100%", backgroundColor: "rgba(29, 29, 42, 0.10)" });
            box(overlay, { position: "absolute", left: "0", top: at, width: "100%", height: "0.06rem", backgroundColor: "rgba(29, 29, 42, 0.10)" });
        }
        const head = row(overlay, { height: "3rem", flexShrink: "0", position: "relative" });
        slashes(head, "1.5rem", C.red);
        heading(head, "Engines", "2rem", C.dark);

        const tabs = row(overlay, { height: "2.3rem", margin: "1.3rem 0 0.6rem 0", flexShrink: "0", position: "relative" });
        for (const name of TABS) {
            const node = box(tabs, { height: "100%", padding: "0 1.1rem", marginRight: "0.3rem", alignItems: "center", borderRadius: "0.22rem", fontSize: "1.1rem" }, name);
            node.setAttribute("data-f1mod", name.toLowerCase());
            clickable(node, name === tab ? LIT : IDLE, name === tab ? LIT : { backgroundColor: "#4a4c68", color: C.cream }, () => { tab = name; if (data) draw(data); });
        }
        const body = column(overlay, { flex: "1 1 0", minHeight: "0", overflowY: "auto", position: "relative" });
        body.setAttribute("data-f1mod", "body");
        if (data) return ({ OVERVIEW: overview, DEVELOPMENT: development, "ENGINE RULES": rules, "CAR RULES": carRules, SEASON: season, PRESEASON: preseason })[tab](body, data);
        const note = panel(body, true, { width: "46rem" });
        box(note, { color: C.cream, fontSize: "1.2rem" }, problem || "Loading\u2026");
        if (problem) clickable(box(note, { alignSelf: "flex-start", marginTop: "1.2rem", padding: "0.6rem 1.6rem", borderRadius: "0.33rem", fontSize: "1.1rem" }, "Try again"),
            LIT, { backgroundColor: "#ffffff", color: C.dark }, refresh);
    }

    // Changes made on the panel show up while the page is open. Nothing is redrawn unless something is different.
    let shown = "", lastAsked = 0, asking = false;
    function keepUp() {
        if (!overlay || !shown || asking || Date.now() - lastAsked < 4000) return;
        const was = shown;
        lastAsked = Date.now();
        asking = true;
        const at = request;
        const x = new XMLHttpRequest();
        const over = () => { asking = false; };
        x.onerror = over;
        x.onload = () => {
            over();
            let data = null;
            try { data = JSON.parse(x.responseText); } catch (e) { return; }
            if (!overlay || at !== request || was !== shown || !data.makers || JSON.stringify(data) === was) return;
            const list = overlay.querySelector("[data-f1mod=body]"), top = list ? list.scrollTop : 0;
            draw(data);
            const again = overlay.querySelector("[data-f1mod=body]");
            if (again) again.scrollTop = top;
        };
        x.open("GET", PANEL + "?t=" + lastAsked);
        x.send();
    }
    setInterval(() => { try { keepUp(); } catch (e) { asking = false; } }, 1000);

    function refresh() {
        draw(null);
        ask(null, (data, problem) => { if (overlay) draw(data, problem); });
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
        overlay = live = null;
        closeScene();
        updateButtons();
        pin();
    }

    // ---- the game's moving background ----

    // The game draws its menus as layers over a live 3D scene. To show that scene behind our page, as the game's own
    // screens do, the panels of the screen underneath are hidden and a see-through light sheet goes under the bar.
    let backdrop = null, watching = 0, hidden = [], unlit = [], litTab = null, sceneReported = false;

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
        const r = rect(node), look = getComputedStyle(node);
        if (!words && !seen(r)) return;  // an empty holder: nothing to see
        hidden.push([node, node.style.opacity, node.style.visibility, look.visibility !== "hidden" && look.opacity !== "0"]);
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
    const isLit = (node) => /(^|\s)toggled(\s|$)/.test(String(node.className || ""));

    function unlight(node) {
        if (isLit(node)) {
            node.className = node.className.replace(/(^|\s)toggled(?=\s|$)/g, "$1untoggled");
            if (unlit.indexOf(node) < 0) unlit.push(node);
        }
        for (const child of kids(node)) unlight(child);
    }

    // Shortcut keys can change the game's screen without a click. Another tab lighting up means that happened: make way.
    function gameMovedOn() {
        const lit = kids(navBar).filter(isLit);
        if (lit.some((t) => t !== litTab)) return true;
        lit.forEach(unlight);  // the game redrew its tab, for example as the mouse went over it
        return false;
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
        litTab = kids(navBar).filter(isLit)[0] || null;
        unlight(navBar);
        watching = setInterval(() => { try { if (gameMovedOn()) hide(); else hideScreen(layer); } catch (e) { /* the game is changing screen */ } }, 200);  // a screen that appears later
        if (!sceneReported) {
            sceneReported = true;
            const names = (nodes) => nodes.slice(0, 40).map((n) => n.className + " | " + place4(rect(n)));
            send({ kept: names(kept), hidden: names(hidden.map((h) => h[0])), groups: names(kids(document.body)), sheetBefore: names([above]) });
        }
        return true;
    }

    // The game's browser ignores an empty value, so a style that wasn't there before has to be removed by name
    function put(node, name, value) {
        if (value) node.style[name] = value; else node.style.removeProperty(name);
    }

    function closeScene() {
        clearInterval(watching);
        const back = hidden;
        for (const [node, opacity, visibility] of back) { put(node, "opacity", opacity); put(node, "visibility", visibility); }
        setTimeout(() => {  // make sure what was on screen really is again
            if (backdrop) return;
            const stuck = back.filter((h) => h[3] && inPage(h[0]) && (getComputedStyle(h[0]).visibility === "hidden" || getComputedStyle(h[0]).opacity === "0"));
            for (const [node] of stuck) { node.style.opacity = "1"; node.style.visibility = "visible"; }
            if (stuck.length) send({ stuck: stuck.map((h) => h[0].className) });
        }, 150);
        const moved = navBar && inPage(navBar) && kids(navBar).some((t) => t !== litTab && isLit(t));
        if (!moved) for (const node of unlit) if (!isLit(node)) node.className = node.className.replace(/(^|\s)untoggled(?=\s|$)/g, "$1toggled");
        if (backdrop && backdrop.parentNode) backdrop.parentNode.removeChild(backdrop);
        hidden = [];
        unlit = [];
        backdrop = null;
    }

    // ---- the other cars on the game's Car Analysis screen ----

    // The game's screen compares two cars. While the others are secret, their column is made see-through and ours keeps
    // its numbers, without the colour that says which car is better. If the screen isn't built as expected, all of it is covered.
    let secret = null, secretAt = 0, faded = [], sign = null, cover = null, told = false, looks = 0;

    function askSecret() {
        if (Date.now() - secretAt < 5000) return;
        secretAt = Date.now();
        const x = new XMLHttpRequest();
        x.onload = () => { try { secret = JSON.parse(x.responseText); } catch (e) { /* asked again soon */ } };
        x.open("GET", PANEL.replace("engines.json", "secret.json") + "?t=" + secretAt);
        x.send();
    }

    const words = (node) => String(node.textContent || "").replace(/\s+/g, " ").trim();
    const hasBoxes = (node) => Array.prototype.some.call(node.childNodes, (n) => n.nodeType === 1);
    const ours = (node) => { for (let n = node; n && n.getAttribute; n = n.parentNode) if (n.getAttribute("data-f1mod")) return true; return false; };

    function onAnalysis() {
        const crumbs = document.querySelectorAll("[class*='Breadcrumb_root']");
        for (const node of crumbs) if (/car analysis/i.test(words(node)) && seen(rect(node))) return true;
        if (crumbs.length || looks++ % 10) return false;
        for (const node of document.querySelectorAll("div, span")) if (!hasBoxes(node) && /^car analysis$/i.test(words(node)) && rect(node).top < window.innerHeight * 0.12 && seen(rect(node))) return true;
        return false;
    }

    function fade(node, name, value) {
        if (node.style[name] === value) return;
        if (!faded.some((f) => f[0] === node && f[1] === name)) faded.push([node, name, node.style[name]]);
        node.style[name] = value;
    }
    function unfade(only) {
        faded = faded.filter(([node, name, was]) => {
            if (only && node !== only) return true;
            put(node, name, was);
            return false;
        });
    }

    // Is this column the player's own car? "ALPINE CAR 1" for a team called Alpine
    function myColumn(text) {
        const plain = (s) => s.toLowerCase().replace(/ car \d+$/, "").trim(), a = plain(text), b = plain(secret.team || "");
        return a.length > 2 && b.length > 2 && (a.indexOf(b) === 0 || b.indexOf(a) === 0);
    }

    // Hides what has to be hidden. Returns whether the screen made sense.
    function hideRivals() {
        const half = window.innerWidth * 0.5, texts = [];
        for (const node of document.querySelectorAll("div, span, p")) {
            if (hasBoxes(node) || !words(node) || ours(node)) continue;
            const r = rect(node);
            if (seen(r) && r.left >= half) texts.push([node, r, words(node)]);
        }
        const heads = texts.filter((t) => / car \d+$/i.test(t[2]) || /^grid average$/i.test(t[2]));
        const pair = heads.filter((h) => heads.some((o) => o !== h && Math.abs(o[1].top - h[1].top) < 6)).sort((a, b) => a[1].left - b[1].left);
        if (pair.length < 2) return false;
        const middle = (r) => r.left + r.width / 2, wide = Math.abs(middle(pair[1][1]) - middle(pair[0][1])), under = pair[0][1].bottom - 2;
        const display = texts.filter((t) => /^display/i.test(t[2]))[0], shown = display && texts.filter((t) => t !== display && Math.abs(t[1].top - display[1].top) < 12).map((t) => t[2]).join(" ");
        const places = !!shown && !/value/i.test(shown);  // places on the grid say as much about the others
        let cells = 0;
        for (const [node, r] of texts) {
            const column = r.top > under && pair.filter((p) => Math.abs(middle(p[1]) - middle(r)) < wide / 2)[0];
            if (!column) continue;
            cells++;
            if (!places && myColumn(column[2])) {
                if (node.style.opacity === "0") unfade(node);
                fade(node, "color", C.cream);
            } else fade(node, "opacity", "0");
        }
        return cells > 0;
    }

    function guard() {
        askSecret();
        const on = !!(secret && secret.hide && !overlay && onAnalysis());
        if (!on) {
            if (faded.length) unfade();
            for (const node of [sign, cover]) if (node && node.parentNode) node.parentNode.removeChild(node);
            sign = cover = null;
            return;
        }
        const clear = hideRivals();
        if (!clear && !cover) {
            cover = box(document.body, { position: "absolute", left: "50%", top: "11.5%", width: "48%", height: "79%", zIndex: "99990", backgroundColor: C.panel, borderRadius: "0.5rem", pointerEvents: "auto" });
            cover.setAttribute("data-f1mod", "cover");
        } else if (clear && cover) { cover.parentNode.removeChild(cover); cover = null; }
        if (!sign) {
            sign = row(document.body, { position: "absolute", left: "50.6%", top: "3.2%", width: "46.8%", height: "4rem", zIndex: "99991", backgroundColor: C.panel, borderRadius: "0.45rem", borderLeft: "0.3rem solid " + C.red,
                padding: "0 1rem", justifyContent: "space-between", fontFamily: "ParagraphFont, sans-serif", pointerEvents: "auto" });
            sign.setAttribute("data-f1mod", "sign");
            label(sign, secret.phase === "before" ? "The other cars are secret until the preseason test." : "The other cars are secret. Go by how they looked at the test.", { fontSize: "1.1rem" });
            press(sign, secret.phase === "before" ? "Plan the test" : "See the test", { marginLeft: "1rem" }, LIT, () => { tab = "PRESEASON"; show(); });
        }
        if (!told) {  // how the screen is built, kept on this PC, so a problem can be fixed without guessing
            told = true;
            setTimeout(() => {
                const x = new XMLHttpRequest();
                x.open("POST", PANEL.replace("engines.json", "report") + "?about=analysis");
                x.setRequestHeader("Content-Type", "text/plain");
                x.send(JSON.stringify({ understood: clear, html: String(document.body.innerHTML).slice(0, 180000) }));
            }, 1500);
        }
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
                for (const [up, width] of widened) put(up, "width", width);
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
    setInterval(() => { try { if (document.body) guard(); } catch (e) { /* the menu is being rebuilt: try again next time */ } }, 100);
    setInterval(() => { try { tick(); } catch (e) { problem = String(e); /* the menu is being rebuilt: try again next time */ } }, 1000);
})();
