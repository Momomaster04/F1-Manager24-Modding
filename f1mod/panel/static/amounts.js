// Spell out each amount as you type, so an extra zero is easy to spot.
document.querySelectorAll("form").forEach(form => {
  const notes = [...form.querySelectorAll("[data-for]")];
  if (!notes.length) return;
  const say = v => v >= 1e6 ? (v / 1e6).toLocaleString("en-US", { maximumFractionDigits: 2 }) + " million" : v.toLocaleString("en-US");
  const refresh = () => notes.forEach(el => { el.textContent = "$" + say(Number(form.elements[el.dataset.for].value)); });
  form.addEventListener("input", refresh);
  form.addEventListener("reset", () => setTimeout(refresh));
  refresh();
});