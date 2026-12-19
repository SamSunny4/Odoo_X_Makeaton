const menu = document.getElementById("menu-toggle");
if (menu) {
  const links = document.getElementById("page-links");
  menu.hidden = false;
  const setOpen = (open) => {
    links.classList.toggle("is-open", open);
    menu.setAttribute("aria-expanded", String(open));
  };
  menu.addEventListener("click", () => setOpen(!links.classList.contains("is-open")));
  links.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && links.classList.contains("is-open")) {
      setOpen(false);
      menu.focus();
    }
  });
}

// Keep any details already entered when switching courses.
const enquiry = document.getElementById("enquiry");
document.querySelectorAll("[data-course]").forEach((link) => {
  link.addEventListener("click", (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    enquiry.elements.course_code.value = link.dataset.course;
    enquiry.scrollIntoView();
    enquiry.elements.name.focus({ preventScroll: true });
  });
});
