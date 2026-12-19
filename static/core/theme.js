(function () {
  const STORAGE_KEY = "fg-theme";
  const root = document.documentElement;

  function currentTheme() {
    return root.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function applyTheme(theme, persist) {
    const next = theme === "dark" ? "dark" : "light";
    root.setAttribute("data-theme", next);
    if (persist) {
      try {
        localStorage.setItem(STORAGE_KEY, next);
      } catch (e) {
        // Ignore storage restrictions in private browsing.
      }
    }
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      const isLanding = document.body && document.body.classList.contains("landing");
      metaTheme.setAttribute(
        "content",
        next === "dark" ? (isLanding ? "#1a1d20" : "#070c17") : (isLanding ? "#3c4044" : "#0f1d38")
      );
    }
    const buttons = document.querySelectorAll("[data-theme-toggle]");
    buttons.forEach((btn) => {
      const isDark = next === "dark";
      btn.setAttribute("aria-pressed", String(isDark));
      btn.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
      const label = btn.querySelector(".theme-toggle-label");
      if (label) label.textContent = isDark ? "Light" : "Dark";
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    applyTheme(currentTheme(), false);
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
      });
    });
  });
})();
