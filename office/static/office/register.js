const school = document.querySelector("#school");
const application = document.querySelector("#application");
const student = document.querySelector("#student");
function updateSteps() {
  const answer = school.elements.has_ll.value;
  application.hidden = answer !== "no";
  student.hidden = !answer;
}
school.addEventListener("change", updateSteps);
window.addEventListener("pageshow", updateSteps);
updateSteps();

const prepare = document.querySelector("#prepare");
prepare.addEventListener("click", async () => {
  const state = school.elements.state;
  const status = document.querySelector("#pdf-status");
  const values = { state: state.selectedOptions[0].text };
  // These inputs deliberately have no name, so school registration never posts them.
  for (const field of document.querySelectorAll("#pdf-fields input, #pdf-fields textarea")) {
    values[field.id] = field.value.trim();
  }
  if (!state.value || !values.applicant) {
    status.textContent = "Choose your state and enter the applicant’s full name first.";
    return;
  }
  prepare.disabled = true;
  status.textContent = "Preparing your copy…";
  try {
    const response = await fetch(document.querySelector("#blank").href);
    if (!response.ok) throw new Error();
    const bytes = await fillFormTwo(await response.arrayBuffer(), values);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([bytes], {type: "application/pdf"}));
    link.download = "Form-2-" + state.value + "-draft.pdf";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    status.textContent = "Your draft is ready. Open it in a PDF reader to finish and save it.";
  } catch (error) {
    status.textContent = error instanceof RangeError ? error.message :
      "Could not prepare this PDF. Try again or use the blank copy.";
  } finally {
    prepare.disabled = false;
  }
});
