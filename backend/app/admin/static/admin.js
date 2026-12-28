document.addEventListener("input", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLInputElement)) {
    return;
  }
  const outputId = target.dataset.weightOutput;
  if (!outputId) {
    return;
  }
  const output = document.getElementById(outputId);
  if (output) {
    output.textContent = target.value;
  }
});

document.addEventListener("change", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLSelectElement) || target.id !== "catalog_id") {
    return;
  }
  const form = document.getElementById("new-recommendation-form");
  if (!(form instanceof HTMLElement)) {
    return;
  }
  const creating = target.value === "new";
  form.hidden = !creating;
  for (const field of form.querySelectorAll("input, textarea, select")) {
    if (
      field instanceof HTMLInputElement ||
      field instanceof HTMLTextAreaElement ||
      field instanceof HTMLSelectElement
    ) {
      field.required = creating;
    }
  }
});

document.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  const toggler = target.closest(".navbar-toggler");
  if (toggler instanceof HTMLButtonElement) {
    const navId = toggler.getAttribute("aria-controls");
    const nav = navId ? document.getElementById(navId) : null;
    if (nav) {
      const expanded = nav.classList.toggle("show");
      toggler.setAttribute("aria-expanded", expanded ? "true" : "false");
    }
    return;
  }
  if (!(target instanceof HTMLButtonElement)) {
    return;
  }
  const message = target.dataset.confirm;
  if (message && !window.confirm(message)) {
    event.preventDefault();
  }
});
