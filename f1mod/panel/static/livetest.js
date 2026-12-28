// The preseason test while it's going on. The panel keeps the clock and works out the laps; this shows how things stand
// about once a second and sends the orders. A part is only drawn again when it's different, so a button never disappears
// from under the mouse.
(function () {
  const post = async (choice) => {
    const reply = await fetch("/ingame/live", { method: "POST", body: JSON.stringify(choice) });
    return reply.json();
  };

  // ---- starting it, letting the team run it, or running it again ----

  const form = document.querySelector("[data-test-plan]");
  if (form) for (const button of form.querySelectorAll("[data-test-go]")) button.addEventListener("click", async () => {
    const value = (name) => form.querySelector(`[name=${name}]`).value, mine = form.querySelector("[name=tyres][value=mine]").checked;
    const days = [0, 1, 2].map((i) => ({ focus: value("focus_" + i), power: value("power_" + i), drivers: [Number(value(`driver_${i}_0`)), Number(value(`driver_${i}_1`))] }));
    const sets = mine ? Object.fromEntries(["C1", "C2", "C3", "C4", "C5"].map((c) => [c, Number(value("sets_" + c))])) : null;
    const reply = await post({ do: button.dataset.testGo, days, sets });
    if (reply.problem) form.querySelector("[data-test-problem]").textContent = reply.problem; else location.reload();
  });
  const again = document.querySelector("[data-test-again]");
  if (again) again.addEventListener("click", async () => { if (!confirm("Run the test again? This one is lost.")) return; await post({ do: "again" }); location.reload(); });

  const page = document.getElementById("live-test");
  if (!page) return;
  const find = (name) => page.querySelector(`[data-${name}]`);
  const orders = { driver: null, tyre: "C3", new: true, laps: 10, focus: "reliability", power: "normal", push: "normal" };
  const FOR = { long: "teaches you about the parts on your car", fast: "helps your next car parts", reliability: "makes your engine last longer" };
  let busy = false, call = 0;

  function el(parent, tag, text, name) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (name) node.className = name;
    parent.append(node);
    return node;
  }
  function press(parent, text, action, name, on) {
    const node = el(parent, "button", text, "btn " + (name || ""));
    node.type = "button";
    if (on !== undefined) node.setAttribute("aria-pressed", String(on));
    node.addEventListener("click", action);
    return node;
  }
  function part(node, shows, paint) {
    const key = JSON.stringify(shows);
    if (node.shownKey === key) return;
    node.shownKey = key;
    node.replaceChildren();
    paint(node);
  }

  async function tell(choice) {
    const mine = ++call;
    try {
      const data = await post(choice);
      if (data.gone) return location.reload();
      find("problem").textContent = data.problem || "";
      if (!data.problem && mine === call) paint(data);
    } catch (e) { find("problem").textContent = "Couldn't reach the control panel."; }
  }

  function paint(d) {
    find("clock").textContent = d.clock;
    find("when").textContent = `Day ${d.day} of ${d.days}, ${d.closed ? "over" : d.half.toLowerCase()}`;
    find("done").style.width = d.part * 100 + "%";
    part(find("buttons"), [d.playing, d.speed, d.closed, d.over], (bar) => {
      if (d.closed) return press(bar, d.over ? "See the results" : "Start day " + (d.day + 1), () => tell({ do: d.over ? "results" : "next" }), "primary");
      press(bar, d.playing ? "Pause" : "Play", () => tell({ do: d.playing ? "pause" : "play" }), "primary play");
      for (const n of d.speeds) press(bar, n + "x", () => tell({ do: "speed", speed: n }), "", n === d.speed);
    });
    page.classList.toggle("red-flag", d.flag);
    const last = d.news[0], text = [d.flag ? "RED FLAG" : "", last ? `${last.at} ${last.team}, ${last.text}` : ""].filter(Boolean).join("  ") || (d.rows.length ? "No problems so far today" : "Nobody has been out yet");
    if (find("news").textContent !== text) find("news").textContent = text;
    part(find("tower"), d.rows, (tower) => d.rows.forEach((r, i) => {
      const line = el(tower, "div", undefined, "test-row" + (r.yours ? " mine" : "") + (r.out ? " out" : ""));
      el(line, "span", i + 1, "pos");
      el(line, "span", "").style.background = r.colour;
      el(line, "span", r.driver, "name");
      el(line, "span", r.gap || r.time, "time");
      el(line, "span", r.tyre, "rubber tyre-" + r.tyre);
      el(line, "span", r.laps + (r.laps === 1 ? " lap" : " laps"));
      el(line, "span", r.out ? "On track" : "Garage", "where");
    }));
    paintCar(d);
    part(find("got"), [d.gains, d.recent], (node) => {
      el(node, "h3", "What you've got so far");
      const list = el(node, "ul");
      for (const g of d.gains) el(list, "li", g);
      if (d.recent.length) el(node, "h3", "Your last runs");
      const runs = el(node, "ul");
      for (const r of d.recent) el(runs, "li", `${r.tyre}, ${r.driver}: ${r.laps} laps, best ${r.best}, average ${r.average}. Tyres now at ${r.tyre_left}%`);
    });
  }

  function paintCar(d) {
    const c = d.car;
    part(find("state"), [c, d.flag], (node) => {
      const words = { over: "The day is over", track: c.part === "out" ? "On its way out" : c.part === "in" ? "Coming in" : `Lap ${c.lap} of ${c.of}`, waiting: "Going out next", repair: "Being fixed until " + c.ready, garage: "In the garage" };
      el(node, "h2", words[c.state]);
      let more = c.driver;
      if (c.state === "track") more += `, ${c.focus.toLowerCase()}. ${c.tyre} tyres: ${c.tyre_left}% life left, on lap ${c.worn + 1} of about ${c.life}.`;
      else if (c.state === "waiting") more += d.flag ? " goes when the red flag is over." : c.ready ? ` goes when the car is ready, at ${c.ready}.` : " is getting in.";
      else if (c.state === "garage" && c.ready) more += ` is back. The car is ready at ${c.ready}.`;
      el(node, "p", more, "muted");
      if (c.times && c.times.length) el(node, "p", c.times.join("  "), "test-times");
    });
    if (!d.drivers.some((p) => p.id === orders.driver && p.left > 5)) orders.driver = [...d.drivers].sort((a, b) => (b.left > 5) - (a.left > 5))[0].id;
    const spot = find("orders"), redo = () => { spot.shownKey = ""; paintCar(d); };
    part(spot, [c.state, c.power, c.push, c.coming, d.hands, d.halt, d.closed, d.over, d.drivers.map((p) => Math.ceil(p.left / 5)), d.sets, orders], (node) => {
      const group = (title, options) => {
        const box = el(node, "div", undefined, "test-choice");
        box.setAttribute("role", "group");
        box.setAttribute("aria-label", title);
        el(box, "span", title, "muted");
        const at = el(box, "div");
        for (const [text, on, action, name] of options) press(at, text, action, name, on);
      };
      const levels = (title, options, now, action) => group(title, options.map((o) => [o.name, o.key === now, () => action(o.key)]));
      if (d.closed) return el(node, "p", d.over ? "All three days are done." : "Everyone goes again tomorrow.");
      if (!d.hands) {
        el(node, "p", "The team is running your car, following your plan.");
        press(node, "Take over", () => tell({ do: "hands", on: true }), "primary");
      } else if (c.state === "track") {
        levels("Engine power", d.power, c.power, (key) => tell({ do: "set", power: key }));
        levels("How hard to push", d.push, c.push, (key) => tell({ do: "set", push: key }));
        el(node, "p", "Changes count from the next lap.", "muted");
        if (c.coming) el(node, "p", "Told to come in"); else press(node, "Bring it in", () => tell({ do: "in" }), "primary");
      } else if (c.state === "waiting") {
        press(node, "Keep it in the garage", () => tell({ do: "hold" }));
      } else {
        const hours = (m) => Math.floor(m / 60) + "h" + (m % 60 >= 5 ? " " + Math.floor(m % 60 / 5) * 5 + "m" : ""), count = (k) => orders.new ? d.sets[k].new : d.sets[k].used;
        group("Driver, and how long they can still have the car", d.drivers.map((p) => [p.name + (d.drivers.length > 1 ? ` (${hours(p.left)})` : ""), p.id === orders.driver, () => { orders.driver = p.id; redo(); }]));
        const life = (k) => !count(k) ? "" : orders.new ? ", 100%" : `, ${d.sets[k].worn[0].left}%`;
        group("Tyres: sets left, and how much life they have", [...Object.keys(d.sets).map((k) => [`${k} (${count(k)})${life(k)}`, k === orders.tyre, () => { orders.tyre = k; redo(); }, "tyre-pick"]),
          ["New", orders.new, () => { orders.new = true; redo(); }], ["Used", !orders.new, () => { orders.new = false; redo(); }]]);
        const left = count(orders.tyre), old = d.sets[orders.tyre].worn;
        if (orders.new) el(node, "p", `New ${orders.tyre} sets have 100% of their life left.`, "muted");
        else if (old.length) el(node, "p", `Life left in your used ${orders.tyre} sets: ${old.map((s) => s.left + "%" + (s.ok ? "" : " (too worn)")).join(", ")}.${left && old.length > 1 ? " The best one goes on." : ""}`, "muted");
        const best = orders.new ? d.sets[orders.tyre].life - 2 : d.sets[orders.tyre].best;
        const tooMuch = left > 0 && orders.laps > best, change = (by) => () => { orders.laps = Math.max(1, Math.min(d.fuel.most, orders.laps + by)); redo(); };
        group("Fuel, in laps at speed", [["\u2212 5", undefined, change(-5)], ["\u2212 1", undefined, change(-1)], ["+ 1", undefined, change(1)], ["+ 5", undefined, change(5)], [`Max ${left ? best : 0}`, left > 0 && orders.laps === best, () => { if (left) orders.laps = best; redo(); }]]);
        const amount = document.createElement("strong");
        amount.className = "test-fuel";
        amount.textContent = `${orders.laps} ${orders.laps === 1 ? "lap" : "laps"}, ${Math.round((orders.laps + d.fuel.spare) * d.fuel.kg)} kg`;
        node.lastChild.lastChild.children[1].after(amount);
        if (left) el(node, "p", tooMuch ? `Too much fuel: these ${orders.tyre} tyres only last ${best} laps.` : `These ${orders.tyre} tyres last up to ${best} laps. Less fuel is quicker.`, tooMuch ? "warn-text" : "muted");
        levels("Work on", d.focus, orders.focus, (key) => { orders.focus = key; redo(); });
        el(node, "p", `Every lap ${FOR[orders.focus]}.`, "muted");
        levels("Engine power", d.power, orders.power, (key) => { orders.power = key; redo(); });
        levels("How hard to push", d.push, orders.push, (key) => { orders.push = key; redo(); });
        const go = press(node, "Send it out", () => tell({ do: "send", ...orders }), "primary");
        go.disabled = tooMuch;
        if (!left) { go.disabled = true; el(node, "p", `No ${orders.new ? "new" : "used"} ${orders.tyre} sets to use`, "warn-text"); }
      }
      const foot = el(node, "div", undefined, "test-foot");
      if (d.hands) {
        press(foot, "Pause when it's back", () => tell({ do: "halt", on: !d.halt }), "", d.halt);
        press(foot, "Team runs the car", () => tell({ do: "hands", on: false }));
      }
      press(foot, "Skip to 19:00", () => { if (confirm("Skip the rest of today? The team runs your car until 19:00.")) tell({ do: "day" }); });
    });
  }

  async function look() {
    if (busy || document.hidden) return;
    busy = true;
    const mine = ++call;
    try {
      const reply = await fetch("/ingame/live.json");
      if (reply.status === 404) return location.reload();
      const data = await reply.json();
      if (mine === call) paint(data);
    } catch (e) { /* the panel is restarting: try again next time */ } finally { busy = false; }
  }
  setInterval(look, 700);
  look();
})();
