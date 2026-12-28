// Line charts for the R&D page. Each <div class="chart" data-source="id"> is drawn from the JSON in #id.
// Every line is in its team's colour with its name at the right end. "Main" lines are thicker.
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const TOP = 14, BOTTOM = 34, LEFT = 48;

  function svg(tag, attrs, parent) {
    const el = document.createElementNS(NS, tag);
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  }

  function html(tag, cls, text, parent) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    parent.appendChild(el);
    return el;
  }

  // The game counts days like a spreadsheet: day 0 is 30 December 1899
  function dayDate(day) { return new Date(Date.UTC(1899, 11, 30) + day * 86400000); }
  function dateText(day) {
    return dayDate(day).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  }

  function valueAt(points, x) {
    let v = null;
    for (const p of points) if (p[0] <= x) v = p[1];
    return v;
  }

  // Gaps are shown with a proper minus sign, and a rounded -0.0 as plain 0.0
  function scoreText(v) { return (Math.abs(v) < 0.05 ? 0 : v).toFixed(1).replace("-", "\u2212"); }

  // A chart can say what its numbers are: places (P1 at the top), points or seconds. Plain scores otherwise
  function shown(data, v, exact) {
    if (data.unit === "place") return "P" + (Number.isInteger(v) ? v : v.toFixed(1));
    if (data.unit === "points") return String(v);
    if (data.unit === "seconds") return exact ? v.toFixed(3) + " s" : +v.toFixed(2) + " s";
    return exact ? scoreText(v) : String(+v.toFixed(2)).replace("-", "\u2212");
  }

  function niceStep(span) {
    const raw = span / 8, power = Math.pow(10, Math.floor(Math.log10(raw)));
    return [1, 2, 5, 10].map(m => m * power).find(s => s >= raw);
  }

  function xTicks(data) {
    if (data.kind === "runs") {
      const every = Math.ceil(data.labels.length / (data.short ? 12 : 7));
      return data.labels.map((label, i) => ({ at: i, label })).filter(t => t.at % every === 0);
    }
    const ticks = [], d = dayDate(data.from);
    let month = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1));
    while (true) {
      const day = Math.round((month - Date.UTC(1899, 11, 30)) / 86400000);
      if (day > data.to) break;
      if (day >= data.from) ticks.push({ at: day, label: month.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" }) });
      month = new Date(Date.UTC(month.getUTCFullYear(), month.getUTCMonth() + 1, 1));
    }
    // Early in a season there may be no month to mark, so show the dates themselves
    return ticks.length ? ticks : [{ at: data.from, label: dateText(data.from) }, { at: data.to, label: dateText(data.to) }];
  }

  function draw(box, data) {
    box.textContent = "";
    const width = box.clientWidth;
    if (!width) return;
    const narrow = width < 560;
    const right = narrow ? 16 : 235;
    // Most of the window, so small gaps between teams are easy to see
    const HEIGHT = data.short ? 420 : narrow ? 420 : Math.round(Math.min(800, Math.max(480, window.innerHeight * 0.78)));
    const values = data.series.flatMap(s => s.points.map(p => p[1]));
    let lo = Math.min(...values), hi = Math.max(...values);
    if (hi - lo < 1) { lo -= 1; hi += 1; }
    const step = data.unit === "place" || data.unit === "points" ? Math.max(1, niceStep(hi - lo)) : niceStep(hi - lo);
    // Fit the scale to the lines instead of rounding it out to the next step, which wastes height
    const pad = (hi - lo) * 0.03;
    lo -= pad;
    hi += pad;
    const X = x => LEFT + (x - data.from) / ((data.to - data.from) || 1) * (width - LEFT - right);
    // Where a lower number is better, it goes at the top
    const Y = y => TOP + (data.low ? y - lo : hi - y) / (hi - lo) * (HEIGHT - TOP - BOTTOM);

    const root = svg("svg", { width, height: HEIGHT, role: "img", tabindex: 0, "aria-label": box.dataset.label }, box);
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
      svg("line", { x1: LEFT, x2: width - right, y1: Y(v), y2: Y(v), class: "grid" }, root);
      svg("text", { x: LEFT - 8, y: Y(v) + 4, "text-anchor": "end", class: "tick" }, root).textContent = shown(data, +v.toFixed(6));
    }
    for (const t of xTicks(data)) {
      svg("text", { x: X(t.at), y: HEIGHT - 8, "text-anchor": "middle", class: "tick" }, root).textContent = t.label;
    }

    // Main lines last, so they sit on top
    const ordered = [...data.series].sort((a, b) => a.main - b.main);
    const ends = [];
    for (const s of ordered) {
      let path = "";
      s.points.forEach((p, i) => {
        // A part's score jumps on the day its design is finished; engine runs are joined point to point
        path += i === 0 ? `M${X(p[0])},${Y(p[1])}` : data.kind === "days" ? `H${X(p[0])}V${Y(p[1])}` : `L${X(p[0])},${Y(p[1])}`;
      });
      if (data.kind === "days") path += `H${X(data.to)}`;
      svg("path", { d: path, stroke: s.colour, class: s.main ? "line main" : "line" }, root);
      const last = s.points[s.points.length - 1][1];
      ends.push({ s, value: last, at: Y(last), y: Y(last) });
    }
    if (narrow) {
      const legend = html("div", "legend", undefined, box);
      for (const e of [...ends].sort((a, b) => b.value - a.value)) {
        const item = html("span", "", undefined, legend);
        html("i", "key", undefined, item).style.background = e.s.colour;
        item.append(e.s.name);
      }
    } else {
      // Spread the names out so they don't overlap, then join each one to the end of its line
      ends.sort((a, b) => a.y - b.y);
      const gap = Math.min(22, (HEIGHT - BOTTOM - TOP) / Math.max(1, ends.length - 1));
      ends.forEach((e, i) => { if (i) e.y = Math.max(e.y, ends[i - 1].y + gap); });
      for (let i = ends.length - 1, floor = HEIGHT - BOTTOM; i >= 0; i--, floor -= gap) ends[i].y = Math.min(ends[i].y, floor);
      for (const e of ends) {
        const x = width - right;
        svg("path", { d: `M${x + 2},${e.at}L${x + 14},${e.y}H${x + 20}`, stroke: e.s.colour, class: "leader" }, root);
        svg("text", { x: x + 25, y: e.y + 4, class: e.s.main ? "end-label main" : "end-label" }, root).textContent =
          (e.s.name.length > 19 ? e.s.name.slice(0, 18).trim() + "…" : e.s.name) + " " + shown(data, +e.value.toFixed(2));
      }
    }

    // Hover or arrow keys: a line at the nearest date, and every series' value there
    const stops = data.kind === "runs" ? data.labels.map((_, i) => i)
      : [...new Set(data.series.flatMap(s => s.points.map(p => p[0])).concat(data.to))].sort((a, b) => a - b);
    const cross = svg("line", { y1: TOP, y2: HEIGHT - BOTTOM, class: "cross", visibility: "hidden" }, root);
    const tip = html("div", "chart-tip", undefined, box);
    tip.hidden = true;
    let at = stops.length - 1;

    function show(i) {
      at = Math.max(0, Math.min(stops.length - 1, i));
      const x = stops[at];
      cross.setAttribute("x1", X(x));
      cross.setAttribute("x2", X(x));
      cross.setAttribute("visibility", "visible");
      tip.textContent = "";
      html("div", "tip-title", data.short ? data.notes[x] : data.kind === "runs" ? data.labels[x] + ", " + data.notes[x] : dateText(x), tip);
      data.series.map(s => ({ s, v: data.short ? (s.points.find(p => p[0] === x) || [])[1] ?? null : valueAt(s.points, x) })).filter(r => r.v !== null).sort((a, b) => data.low ? a.v - b.v : b.v - a.v)
        .forEach(({ s, v }) => {
          const row = html("div", s.main ? "tip-row named" : "tip-row", undefined, tip);
          html("i", "key", undefined, row).style.background = s.colour;
          html("strong", "", data.unit ? shown(data, v, true) : scoreText(v), row);
          html("span", "", s.name, row);
        });
      tip.hidden = false;
      const left = X(x) + 14;
      tip.style.left = Math.max(0, left + tip.offsetWidth > width ? X(x) - 14 - tip.offsetWidth : left) + "px";
    }
    function hide() { tip.hidden = true; cross.setAttribute("visibility", "hidden"); }

    root.addEventListener("pointermove", e => {
      const x = e.clientX - root.getBoundingClientRect().left;
      let best = 0;
      stops.forEach((s, i) => { if (Math.abs(X(s) - x) < Math.abs(X(stops[best]) - x)) best = i; });
      show(best);
    });
    root.addEventListener("pointerleave", hide);
    root.addEventListener("focus", () => { if (root.matches(":focus-visible")) show(stops.length - 1); });
    root.addEventListener("blur", hide);
    root.addEventListener("keydown", e => {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") { show(at + (e.key === "ArrowLeft" ? -1 : 1)); e.preventDefault(); }
      if (e.key === "Escape") hide();
    });
  }

  document.querySelectorAll(".chart").forEach(box => {
    const data = JSON.parse(document.getElementById(box.dataset.source).textContent);
    let width = 0;
    new ResizeObserver(() => {
      if (box.clientWidth !== width) { width = box.clientWidth; draw(box, data); }
    }).observe(box);
  });
})();
