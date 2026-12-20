// Lists the boxes you've changed on an edit page, highlights them, and enables Save only when there's something to save.
(function () {
  const form = document.getElementById("edit-form");
  if (!form) return;
  const fields = [...form.querySelectorAll("[data-label]")];
  const list = document.getElementById("pending");
  const nothing = document.getElementById("nothing");
  const button = document.getElementById("save-btn");
  const extra = document.getElementById("pending-extra");

  const isBox = el => el.type === "checkbox";
  const shown = el => isBox(el) ? (el.checked ? "yes" : "no")
    : el.tagName === "SELECT" ? el.options[el.selectedIndex].text : el.value;
  const original = el => isBox(el) ? (el.defaultChecked ? "yes" : "no")
    : el.tagName === "SELECT" ? [...el.options].find(o => o.defaultSelected)?.text ?? ""
    : el.defaultValue;
  const changed = el => isBox(el) ? el.checked !== el.defaultChecked
    : el.tagName === "SELECT" ? !el.options[el.selectedIndex].defaultSelected
    : el.value.trim() !== el.defaultValue && !(el.type === "number" && Number(el.value) === Number(el.defaultValue));

  function refresh() {
    list.innerHTML = "";
    let count = 0;
    for (const el of fields) {
      const isChanged = changed(el);
      el.classList.toggle("changed-input", isChanged);
      if (!isChanged) continue;
      count++;
      const li = document.createElement("li");
      li.textContent = `${el.dataset.label}: ${original(el)}${el.dataset.unit || ""} → ${shown(el)}${el.dataset.unit || ""}`;
      list.appendChild(li);
    }
    const problem = window.pendingCheck ? window.pendingCheck() : "";
    if (extra) extra.textContent = problem;
    nothing.hidden = count > 0;
    button.disabled = count === 0 || Boolean(problem);
  }

  form.addEventListener("input", refresh);
  form.addEventListener("change", refresh);
  form.addEventListener("reset", () => setTimeout(refresh));
  refresh();
})();
