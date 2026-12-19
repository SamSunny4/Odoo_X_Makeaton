const form = document.querySelector("#send-code");
const button = form.querySelector("button");
const notice = document.querySelector("#security-status");

function failed() {
  button.disabled = true;
  notice.textContent = "Security check unavailable. Check your connection and reload the page.";
}

async function prepare() {
  const { initializeApp } = await import("https://www.gstatic.com/firebasejs/13.5.1/firebase-app.js");
  const { initializeAuth, inMemoryPersistence, RecaptchaVerifier } =
    await import("https://www.gstatic.com/firebasejs/13.5.1/firebase-auth.js");
  const config = JSON.parse(document.querySelector("#firebase-config").textContent);
  const auth = initializeAuth(initializeApp(config), { persistence: inMemoryPersistence });
  const captcha = new RecaptchaVerifier(auth, "captcha", {
    size: "normal",
    callback: () => {
      button.disabled = false;
      notice.textContent = "Security check complete.";
    },
    "expired-callback": () => {
      button.disabled = true;
      notice.textContent = "Security check expired. Complete it again.";
    },
    "error-callback": failed,
  });
  await captcha.render();
  notice.textContent = "Complete the security check to request a code.";
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    try {
      form.elements.recaptcha.value = await captcha.verify();
      form.submit();
    } catch {
      failed();
    }
  });
}

prepare().catch(failed);
