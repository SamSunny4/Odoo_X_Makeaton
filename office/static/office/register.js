const school = document.querySelector("#school");
const application = document.querySelector("#application");
const student = document.querySelector("#student");
const prefField = document.querySelector("#instructor-preference-field");
const prefCheckbox = school.elements.instructor_preference;

function updateSteps() {
  const answer = school.elements.has_ll.value;
  application.hidden = answer !== "no";
  student.hidden = !answer;

  const gender = school.elements.gender ? school.elements.gender.value : "";
  const showWomanPref = gender === "female" || gender === "prefer_not_to_say";
  if (prefField) {
    prefField.hidden = !showWomanPref;
  }
  if (!showWomanPref && prefCheckbox) {
    prefCheckbox.checked = false;
  }
}

school.addEventListener("change", updateSteps);
window.addEventListener("pageshow", updateSteps);
updateSteps();
