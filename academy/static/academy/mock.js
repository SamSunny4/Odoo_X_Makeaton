(() => {
  const form = document.getElementById("mock-test");
  if (!form) return;
  const items = Array.from(form.querySelectorAll("fieldset"));
  const meter = document.getElementById("mock-meter");
  const prev = document.getElementById("mock-prev");
  const next = form.querySelector('[type="submit"]');
  let current = 0;
  function show(index, focus) {
    current = index;
    items.forEach((item, i) => { item.hidden = i !== index; });
    meter.hidden = false;
    meter.querySelector("span").textContent = `Question ${index + 1} of ${items.length}`;
    meter.querySelector("progress").value = index + 1;
    prev.hidden = index === 0;
    next.textContent = index === items.length - 1 ? "See my score →" : "Next question →";
    if (focus) items[index].querySelector("legend").focus();
  }
  const answered = item => item.querySelector("input:checked");
  form.noValidate = true;
  form.addEventListener("submit", event => {
    if (!answered(items[current])) {
      event.preventDefault();
      items[current].querySelector("input").reportValidity();
    } else if (current < items.length - 1) {
      event.preventDefault();
      show(current + 1, true);
    } else {
      const missing = items.findIndex(item => !answered(item));
      if (missing !== -1) {
        event.preventDefault();
        show(missing, true);
      }
    }
  });
  prev.addEventListener("click", () => show(current - 1, true));
  show(Math.max(0, items.findIndex(item => !answered(item))), false);
})();
