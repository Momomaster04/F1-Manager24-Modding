// Click a heading in a .sortable table to sort by it; click again to turn it round.
// A cell sorts by its data-v if it has one, otherwise by its text.
document.querySelectorAll("table.sortable").forEach(table => {
  const heads = [...table.tHead.rows[0].cells];
  heads.forEach((th, column) => {
    if (!th.textContent.trim()) return;
    const button = document.createElement("button");
    button.type = "button";
    button.append(...th.childNodes);
    th.append(button);
    button.addEventListener("click", () => {
      const now = th.getAttribute("aria-sort");
      // Numbers start with the highest, names start with A
      const order = now ? (now === "ascending" ? "descending" : "ascending") : th.classList.contains("num") ? "descending" : "ascending";
      heads.forEach(h => h.removeAttribute("aria-sort"));
      th.setAttribute("aria-sort", order);
      const value = row => row.cells[column].dataset.v ?? row.cells[column].textContent.trim();
      const compare = (a, b) => {
        const x = value(a), y = value(b), blank = (x === "") - (y === "");
        if (blank) return blank; // blanks always go last
        const difference = x !== "" && !isNaN(x) && !isNaN(y) ? x - y : x.localeCompare(y);
        return order === "ascending" ? difference : -difference;
      };
      table.tBodies[0].append(...[...table.tBodies[0].rows].sort(compare));
    });
  });
});