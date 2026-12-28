// Small touches for every page: surnames that stand out, and long explanations behind a "?".
(function () {
  // "Max Verstappen" -> Max VERSTAPPEN, as on TV. The capitals come from the style, so the text stays the same
  for (const el of document.querySelectorAll(".driver")) {
    const name = el.textContent.trim(), space = name.indexOf(" ");
    if (space < 0) continue;
    const last = document.createElement("b");
    last.textContent = name.slice(space + 1);
    el.replaceChildren(name.slice(0, space + 1), last);
  }

  const reveal = document.querySelector("[data-reveal]");
  if (reveal) reveal.addEventListener("click", () => {
    const page = document.querySelector(".spoiled");
    page.classList.remove("spoiled");
    page.removeAttribute("inert");
    document.getElementById("spoiler").remove();
  });

  document.querySelectorAll("p.help").forEach((text, i) => {
    let before = text.previousElementSibling;
    while (before && !before.matches("h1, h2, h3, .race-head")) before = before.previousElementSibling;
    const heading = before && (before.matches(".race-head") ? before.querySelector("h1, h2, h3") : before);
    if (!heading) return;
    const button = document.createElement("button");
    text.id = text.id || "help-" + i;
    text.hidden = true;
    Object.assign(button, { type: "button", className: "help-button", textContent: "?", title: "How this works" });
    button.setAttribute("aria-label", "How this works");
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-controls", text.id);
    button.addEventListener("click", () => {
      text.hidden = !text.hidden;
      button.setAttribute("aria-expanded", String(!text.hidden));
    });
    heading.append(button);
  });
})();
