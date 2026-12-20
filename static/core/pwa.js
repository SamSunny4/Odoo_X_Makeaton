(function () {
  // Register root-scoped service worker for cross-platform PWA installability & offline shell.
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {
        // Ignore registration issues on unsupported or non-secure origins.
      });
    });
  }

  let deferredPrompt = null;
  const isStandalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
  const isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const isSafari = /safari/i.test(navigator.userAgent) && !/chrome|crios|fxios|edgios/i.test(navigator.userAgent);

  function syncInstallButtons(show) {
    document.querySelectorAll("[data-install-app]").forEach((btn) => {
      btn.hidden = isStandalone || !show;
    });
  }

  function showIosTip() {
    const existing = document.getElementById("fg-ios-install-tip");
    if (existing) {
      existing.hidden = false;
      return;
    }
    const tip = document.createElement("div");
    tip.id = "fg-ios-install-tip";
    tip.className = "pwa-tip";
    tip.setAttribute("role", "status");
    tip.innerHTML =
      "<span><strong>Install FirstGear:</strong> tap the <strong>Share</strong> button, then choose <strong>Add to Home Screen</strong>.</span>" +
      "<button type=\"button\" class=\"pwa-tip-close\" aria-label=\"Dismiss\">Got it</button>";
    tip.querySelector("button").addEventListener("click", () => {
      tip.hidden = true;
    });
    document.body.appendChild(tip);
  }

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event;
    syncInstallButtons(true);
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    syncInstallButtons(false);
  });

  document.addEventListener("DOMContentLoaded", () => {
    if (!isStandalone && isIOS && isSafari) {
      syncInstallButtons(true);
    }

    document.querySelectorAll("[data-install-app]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (deferredPrompt) {
          deferredPrompt.prompt();
          await deferredPrompt.userChoice.catch(() => null);
          deferredPrompt = null;
          syncInstallButtons(false);
          return;
        }
        if (isIOS) {
          showIosTip();
        }
      });
    });
  });
})();
