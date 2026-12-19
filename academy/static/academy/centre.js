// Ordinary anchor links still work when JavaScript is disabled.
(() => {
  const nav = document.querySelector(".centre-nav");
  if (!nav) return;
  const sections = Array.from(nav.querySelectorAll("a"), link => ({
    link, section: document.getElementById(link.hash.slice(1))
  }));
  if (sections.some(item => !item.section)) return;
  function update() {
    const current = sections.find(item => item.link.hash === location.hash) || sections[0];
    for (const item of sections) {
      item.section.hidden = item !== current;
      if (item === current) item.link.setAttribute("aria-current", "location");
      else item.link.removeAttribute("aria-current");
    }
    if (location.hash && nav.getBoundingClientRect().top < 0) {
      nav.scrollIntoView({block: "start"});
    }
  }
  window.addEventListener("hashchange", update);
  update();
})();
