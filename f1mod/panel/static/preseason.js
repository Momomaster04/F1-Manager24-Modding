// Plays a preseason test day back in about a minute. Every lap was worked out by the panel; this only shows them.
(function () {
  const source = document.getElementById("test-laps"), live = document.getElementById("live");
  if (!source || !live) return;
  const data = JSON.parse(source.textContent), LENGTH = data.half * 2, SECONDS = 60, FRAME = 100;
  const find = (name) => live.querySelector("[data-" + name + "]");
  const slider = find("time"), play = find("play"), tower = find("tower");
  let day = 0, now = 0, timer = null;

  const lapTime = (ms) => ms ? Math.floor(ms / 60000) + ":" + (ms % 60000 / 1000).toFixed(3).padStart(6, "0") : "No time";
  const clock = (t) => {
    const half = t < data.half ? 0 : 1, minutes = Math.floor((t - half * data.half) / 60);
    return (data.clock[half] + Math.floor(minutes / 60)) + ":" + String(minutes % 60).padStart(2, "0");
  };

  // Where everyone stands at a moment: the best lap, the laps done and whether they're out on track
  function standing(t) {
    const rows = {};
    for (const [team, driver, tyre, start, laps, back] of data.days[day].runs) {
      if (start > t) break;  // they are in order
      const row = rows[driver] = rows[driver] || { driver, team, best: 0, tyre: "", laps: 0, out: false };
      let at = start, done = 0;
      for (const lap of laps) {
        at += lap / 1000;
        if (at > t) break;
        done++;
        const quick = done > 1 && (done < laps.length || !back);
        if (quick && (!row.best || lap < row.best)) { row.best = lap; row.tyre = tyre; }
      }
      row.laps += done;
      if (done < laps.length) row.out = true;
    }
    return Object.values(rows).sort((a, b) => (a.best || 1e9) - (b.best || 1e9) || b.laps - a.laps);
  }

  function cell(parent, text, name) {
    const node = document.createElement("span");
    node.textContent = text;
    if (name) node.className = name;
    parent.append(node);
    return node;
  }

  function draw() {
    const rows = standing(now >= LENGTH ? Infinity : now), best = rows.length ? rows[0].best : 0;
    slider.value = now;
    find("clock").textContent = clock(now);
    find("half").textContent = now < data.half ? "Morning" : "Afternoon";
    for (const b of live.querySelectorAll("[data-day]")) b.setAttribute("aria-pressed", String(Number(b.dataset.day) === day));
    tower.replaceChildren(...rows.map((r, i) => {
      const line = document.createElement("div"), team = data.teams[r.team];
      line.className = "test-row" + (r.team === data.mine ? " mine" : "") + (r.out ? " out" : "");
      cell(line, i + 1, "pos");
      cell(line, "").style.background = team.colour;
      cell(line, data.drivers[r.driver], "name");
      cell(line, i && r.best ? "+" + ((r.best - best) / 1000).toFixed(3) : lapTime(r.best), "time");
      cell(line, r.tyre, "rubber tyre-" + r.tyre);
      cell(line, r.laps + (r.laps === 1 ? " lap" : " laps"));
      cell(line, r.out ? "On track" : "Garage", "where");
      return line;
    }));
    const flag = data.days[day].flags.some(([from, to]) => now >= from && now < to);
    const last = data.days[day].events.filter((e) => e[0] <= now && now - e[0] < 1500).pop();
    live.classList.toggle("red-flag", flag);
    find("news").textContent = [flag ? "RED FLAG" : "", last ? clock(last[0]) + " " + data.teams[last[1]].name + ", " + data.drivers[last[2]] + ": " + last[3].toLowerCase() : ""].filter(Boolean).join("  ") || "\u00a0";
  }

  function stop() {
    clearInterval(timer);
    timer = null;
    play.textContent = now >= LENGTH ? "Watch again" : "Watch";
  }
  function start() {
    if (now >= LENGTH) now = 0;
    play.textContent = "Pause";
    timer = setInterval(() => {
      now = Math.min(LENGTH, now + LENGTH / SECONDS * FRAME / 1000);
      draw();
      if (now >= LENGTH) stop();
    }, FRAME);
  }
  play.addEventListener("click", () => timer ? stop() : start());
  slider.addEventListener("input", () => { now = Number(slider.value); draw(); });
  find("end").addEventListener("click", () => { now = LENGTH; stop(); draw(); });
  for (const b of live.querySelectorAll("[data-day]")) b.addEventListener("click", () => { day = Number(b.dataset.day); now = 0; stop(); draw(); });
  draw();
})();
