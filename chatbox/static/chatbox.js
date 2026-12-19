(function () {
  const root = document.getElementById("fg-chatbox");
  if (!root) return;

  const endpoint = root.dataset.endpoint || "/api/chat";
  const launcher = document.getElementById("fg-chat-toggle");
  const panel = document.getElementById("fg-chat-panel");
  const closeBtn = document.getElementById("fg-chat-close");
  const logEl = document.getElementById("fg-chat-log");
  const chipsEl = document.getElementById("fg-chat-chips");
  const form = document.getElementById("fg-chat-form");
  const input = document.getElementById("fg-chat-input");
  const sendBtn = document.getElementById("fg-chat-send");

  let state = { flow: null, lead: {} };
  let initialized = false;

  function appendMessage(text, kind) {
    const bubble = document.createElement("div");
    bubble.className = "fg-msg " + kind;
    bubble.textContent = text;
    logEl.appendChild(bubble);
    logEl.scrollTop = logEl.scrollHeight;
  }

  function renderChips(suggestions) {
    chipsEl.innerHTML = "";
    (suggestions || []).forEach((label) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "fg-chat-chip";
      btn.textContent = label;
      btn.addEventListener("click", () => sendMessage(label));
      chipsEl.appendChild(btn);
    });
  }

  async function sendMessage(text) {
    const clean = (text || "").trim();
    if (!clean || sendBtn.disabled) return;

    appendMessage(clean, "fg-msg-user");
    input.value = "";
    sendBtn.disabled = true;
    chipsEl.querySelectorAll("button").forEach(btn => btn.disabled = true);

    try {
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: clean, state }),
      });
      const data = await res.json();
      state = data.state || { flow: null, lead: {} };
      appendMessage(
        data.reply || "Sorry, I couldn't respond right now.",
        data.blocked ? "fg-msg-bot fg-msg-warn" : "fg-msg-bot"
      );
      renderChips(data.suggestions);
      window.dispatchEvent(new CustomEvent("fg-chatbox-turn", { detail: data }));
    } catch (err) {
      appendMessage("Connection error — make sure the chatbox test server is running.", "fg-msg-bot fg-msg-warn");
    } finally {
      sendBtn.disabled = false;
      chipsEl.querySelectorAll("button").forEach(btn => btn.disabled = false);
      input.focus();
    }
  }

  async function openPanel() {
    panel.hidden = false;
    launcher.setAttribute("aria-expanded", "true");
    if (!initialized) {
      initialized = true;
      try {
        const res = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: "", state }),
        });
        const data = await res.json();
        appendMessage(data.reply, "fg-msg-bot");
        renderChips(data.suggestions);
      } catch (err) {
        appendMessage("Hi! Ask me about FirstGear courses, fees, or callbacks.", "fg-msg-bot");
      }
    }
    input.focus();
  }

  function closePanel() {
    panel.hidden = true;
    launcher.setAttribute("aria-expanded", "false");
    launcher.focus();
  }

  launcher.addEventListener("click", () => {
    if (panel.hidden) openPanel();
    else closePanel();
  });

  closeBtn.addEventListener("click", closePanel);

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) closePanel();
  });

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(input.value);
  });

  if (root.dataset.autoOpen === "true") {
    openPanel();
  }
})();
