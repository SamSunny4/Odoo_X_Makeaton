(() => {
  const form = document.getElementById("sign-quiz");
  if (!form) return;
  const steps = Array.from(form.querySelectorAll("fieldset"));
  const meter = document.getElementById("quiz-meter");
  const back = document.getElementById("quiz-back");
  const next = document.getElementById("quiz-next");
  const finish = form.querySelector("[value=quiz]");
  let active = 0;
  function show(index, focus = true) {
    active = index;
    steps.forEach((step, i) => {
      step.disabled = step.hidden = i !== index;
    });
    back.hidden = !index;
    next.hidden = index === steps.length - 1;
    finish.hidden = !next.hidden;
    meter.hidden = false;
    meter.querySelector("output").textContent = "Question " + (index+1) + " of " + steps.length;
    meter.querySelector("progress").value = index + 1;
    if (focus) steps[index].focus();
  }
  back.onclick = () => show(active - 1);
  next.onclick = () => { if (form.reportValidity()) show(active + 1); };
  form.onsubmit = event => {
    const missing = steps.findIndex(step => !step.querySelector("input:checked"));
    if (missing !== -1) {
      event.preventDefault();
      show(missing);
      form.reportValidity();
      return;
    }
    steps.forEach(step => step.disabled = false);
  };
  show(0, false);
})();
