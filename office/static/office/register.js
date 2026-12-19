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

const photo = school.elements.photo;
const preview = document.querySelector("#portrait-preview");
const placeholder = preview.src;
const statusText = document.querySelector("#photo-status");
let previewUrl;

function updatePhoto() {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  const file = photo.files[0];
  let error = "";
  if (file && !["image/jpeg", "image/png"].includes(file.type)) {
    error = "Choose a JPEG or PNG photo.";
  } else if (file && file.size > 2000000) {
    error = "Choose a photo up to 2 MB.";
  }
  statusText.textContent = error;
  photo.setCustomValidity(error);
  previewUrl = file && !error ? URL.createObjectURL(file) : null;
  preview.src = previewUrl || placeholder;
}
photo.addEventListener("change", updatePhoto);
window.addEventListener("pageshow", updatePhoto);
