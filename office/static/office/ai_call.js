(function () {
  const root = document.getElementById("fg-call-ui");
  if (!root || root.dataset.enabled !== "true") return;

  const endpoint = root.dataset.endpoint;
  const csrf = root.dataset.csrf;
  const fallbackHref = root.dataset.phoneHref || "tel:+910000000000";
  const panel = document.getElementById("fg-call-panel");
  const launcher = document.getElementById("fg-call-toggle");
  const heroBtn = document.getElementById("fg-call-hero");
  const closeBtn = document.getElementById("fg-call-close");
  const resetBtn = document.getElementById("fg-call-reset");
  const toggleCallBtn = document.getElementById("fg-call-action");
  const muteBtn = document.getElementById("fg-call-mute");
  const speakerBtn = document.getElementById("fg-call-speaker");
  const interruptBtn = document.getElementById("fg-call-interrupt");
  const replayBtn = document.getElementById("fg-call-replay");
  const timerEl = document.getElementById("fg-call-timer");
  const orbEl = document.getElementById("fg-call-orb");
  const eqBars = Array.from(document.querySelectorAll("#fg-call-eq span"));
  const statusEl = document.getElementById("fg-call-status");
  const captionEl = document.getElementById("fg-call-caption");
  const pauseFillEl = document.getElementById("fg-call-pause-fill");
  const logEl = document.getElementById("fg-call-log");
  const form = document.getElementById("fg-call-form");
  const input = document.getElementById("fg-call-input");
  const leadForm = document.getElementById("fg-call-lead-form");
  const leadOut = document.getElementById("fg-call-lead-status");

  let history = [];
  let lastReply = "";
  let speakerOn = true;
  const modifiedFields = new Set();

  if (leadForm) {
    leadForm.addEventListener("input", (e) => {
      if (e.target.name) modifiedFields.add(e.target.name);
      leadOut.textContent = "";
    });
  }

  function addMessage(text, who, meta) {
    const el = document.createElement("div");
    el.className = "fg-call-msg " + (who === "user" ? "fg-call-msg-user" : "fg-call-msg-bot");
    el.textContent = text;
    if (meta) {
      const m = document.createElement("span");
      m.className = "fg-call-msg-meta";
      m.textContent = meta;
      el.appendChild(m);
    }
    logEl.appendChild(el);
    logEl.scrollTop = logEl.scrollHeight;
  }

  async function postJson(payload) {
    const res = await fetch(endpoint, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrf || "",
      },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || "Request failed");
      err.status = res.status;
      throw err;
    }
    return data;
  }

  async function handleTurn(text) {
    const clean = (text || "").trim();
    if (!clean) return "";
    addMessage(clean, "user");
    try {
      const data = await postJson({ action: "turn", message: clean, history });
      history = Array.isArray(data.history) ? data.history : history;
      lastReply = data.reply || "";
      addMessage(lastReply, "bot", data.engine || "");
      replayBtn.disabled = !lastReply;
      if (data.fields && leadForm) {
        for (const [key, value] of Object.entries(data.fields)) {
          if (modifiedFields.has(key)) continue;
          const field = leadForm.elements.namedItem(key);
          if (field) field.value = String(value);
        }
      }
      if (data.ready_to_save && leadForm) {
        const details = leadForm.closest("details");
        if (details) details.open = true;
        if (leadOut && !leadOut.textContent) {
          leadOut.textContent = "All details ready — review and click Save callback request.";
        }
      }
      return lastReply;
    } catch (err) {
      if (err.status === 503) {
        statusEl.textContent = "AI calling unavailable · opening dialer";
        window.location.href = fallbackHref;
        return "";
      }
      const msg = "Could not reach AI receptionist. Please try again or dial the school.";
      addMessage(msg, "bot", "Offline");
      return msg;
    }
  }

  function updateControls(state) {
    panel.dataset.state = state;
    const active = Boolean(call && call.active);
    toggleCallBtn.textContent = active ? "End call" : "Start call";
    toggleCallBtn.classList.toggle("end-call", active);
    toggleCallBtn.classList.toggle("primary-call", !active);
    muteBtn.disabled = !active;
    muteBtn.classList.toggle("active", Boolean(call && call.muted));
    muteBtn.textContent = call && call.muted ? "Unmute" : "Mute";
    interruptBtn.hidden = state !== "speaking";
  }

  const VoiceCall = window.FirstGearVoiceCall;
  const call = VoiceCall
    ? new VoiceCall({
        pauseMs: 1150,
        onState(state, note) {
          statusEl.textContent = note || state;
          updateControls(state);
        },
        onCaption(text) {
          captionEl.textContent = text;
        },
        onLevel(level) {
          if (orbEl) orbEl.style.setProperty("--level", level.toFixed(3));
          const weights = [0.55, 0.9, 1, 0.85, 0.5];
          eqBars.forEach((bar, i) => {
            bar.style.height = Math.round(5 + level * 13 * weights[i]) + "px";
          });
        },
        onPauseProgress(pct) {
          if (pauseFillEl) pauseFillEl.style.width = Math.round(pct * 100) + "%";
        },
        onTimer(text) {
          if (timerEl) timerEl.textContent = text;
        },
        onError(msg) {
          statusEl.textContent = msg;
        },
        onTurn: handleTurn,
      })
    : null;

  toggleCallBtn.addEventListener("click", () => {
    if (!call) {
      statusEl.textContent = "Live calls need Chrome or Edge. You can type below.";
      return;
    }
    if (call.active) call.end("Call ended · review transcript or callback below");
    else call.start();
  });

  muteBtn.addEventListener("click", () => {
    if (!call || !call.active) return;
    call.toggleMute();
    updateControls(call.state);
  });

  speakerBtn.addEventListener("click", () => {
    speakerOn = !speakerOn;
    speakerBtn.textContent = speakerOn ? "Speaker on" : "Speaker off";
    speakerBtn.classList.toggle("active", !speakerOn);
    if (call) call.setSpeaker(speakerOn);
  });

  interruptBtn.addEventListener("click", () => call?.interrupt());
  replayBtn.addEventListener("click", () => {
    if (!lastReply) return;
    if (call) call.speak(lastReply, { resumeAfter: call.active && !call.muted });
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const typed = input.value.trim();
    if (!typed) return;
    input.value = "";
    if (call && call.active) {
      call.stopSpeaking();
      statusEl.textContent = "Thinking…";
      const reply = await handleTurn(typed);
      if (reply && speakerOn) call.speak(reply, { resumeAfter: !call.muted });
      else if (!call.muted) call.interrupt();
    } else {
      statusEl.textContent = "Thinking…";
      const reply = await handleTurn(typed);
      if (reply && speakerOn && call) call.speak(reply, { resumeAfter: false });
      statusEl.textContent = "Ready · tap Start call or type";
    }
  });

  if (leadForm) {
    leadForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      leadOut.textContent = "Saving…";
      const payload = {
        action: "save_lead",
        name: leadForm.elements.name.value,
        phone: leadForm.elements.phone.value,
        course_code: leadForm.elements.course_code.value,
        preferred_time: leadForm.elements.preferred_time.value,
        has_ll: leadForm.elements.has_ll.value === "true",
      };
      try {
        await postJson(payload);
        leadOut.textContent = "Callback saved! Our office team will follow up.";
      } catch (err) {
        leadOut.textContent = err.message || "Could not save callback.";
      }
    });
  }

  function resetTranscript() {
    call?.end("Ready · tap Start call");
    history = [];
    lastReply = "";
    modifiedFields.clear();
    if (timerEl) timerEl.textContent = "00:00";
    if (leadForm) leadForm.reset();
    if (leadOut) leadOut.textContent = "";
    replayBtn.disabled = true;
    logEl.replaceChildren();
    addMessage(
      "Hi! I’m FirstGear’s AI receptionist in Pune. Speak naturally — I detect pauses automatically and reply aloud.",
      "bot",
      "Ready"
    );
  }

  function openPanel({ autoStart = false } = {}) {
    panel.hidden = false;
    launcher?.setAttribute("aria-expanded", "true");
    if (!logEl.children.length) resetTranscript();
    updateControls(call ? call.state : "idle");
    if (autoStart && call && !call.active && VoiceCall.isSupported()) {
      call.start();
    } else if (autoStart && (!call || !VoiceCall.isSupported())) {
      statusEl.textContent = "Live calls need Chrome or Edge · typing works here";
    }
  }

  function closePanel() {
    call?.end("Call ended");
    panel.hidden = true;
    launcher?.setAttribute("aria-expanded", "false");
  }

  launcher?.addEventListener("click", () => (panel.hidden ? openPanel({ autoStart: true }) : closePanel()));
  heroBtn?.addEventListener("click", () => openPanel({ autoStart: true }));
  closeBtn?.addEventListener("click", closePanel);
  resetBtn?.addEventListener("click", resetTranscript);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !panel.hidden) closePanel();
  });
})();
