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
  let history = [];
  let initialized = false;

  function csrfToken() {
    if (root.dataset.csrf) return root.dataset.csrf;
    const field = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return field ? field.value : "";
  }

  function requestHeaders() {
    const headers = { "Content-Type": "application/json" };
    const token = csrfToken();
    if (token) headers["X-CSRFToken"] = token;
    return headers;
  }

  async function postTurn(message) {
    const res = await fetch(endpoint, {
      method: "POST",
      credentials: "same-origin",
      signal: typeof AbortSignal !== "undefined" ? AbortSignal.timeout?.(15000) : undefined,
      headers: requestHeaders(),
      body: JSON.stringify({ message, state, history: history.slice(-10) }),
    });
    if (!res.ok) {
      throw new Error("HTTP " + res.status);
    }
    return res.json();
  }

  const icons = {
    wheel: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2"/><path d="M3 10h7m4 0h7m-9 4v7"/>',
    chat: '<path d="M20 11a8 8 0 0 1-8 8H8l-5 3 1-7a8 8 0 1 1 16-4Z"/><path d="M8 10h8m-8 4h5"/>',
    reset: '<path d="M3 11a9 9 0 1 1 3 8M3 4v7h7"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    send: '<path d="M12 20V4m-7 7 7-7 7 7"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
    phone: '<path d="M5 3h4l2 5-3 2a15 15 0 0 0 6 6l2-3 5 2v4a2 2 0 0 1-2 2A17 17 0 0 1 3 5a2 2 0 0 1 2-2Z"/>',
    card: '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="8" cy="11" r="2"/><path d="M5 16q3-4 6 0m3-6h5m-5 4h4"/>',
    file: '<path d="M5 3h10l4 4v14H5zM9 11h6m-6 4h5"/>',
    next: '<path d="m9 6 6 6-6 6"/>'
  };
  function icon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.innerHTML = icons[name];
    return svg;
  }
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    node.className = cls;
    if (text) node.textContent = text;
    return node;
  }
  const topics = new Map([
    ["Compare all courses", ["Courses & fees", "wheel"]],
    ["How do credits work?", ["Lesson credits", "card"]],
    ["Choose an instructor", ["Choose an instructor", "wheel"]],
    ["More questions", ["More questions", "chat"]],
    ["Which course includes a licence?", ["Licence package", "card"]],
    ["Timings & cancellation rule", ["Hours & cancellations", "clock"]],
    ["Form 2 & learner's licence", ["Form 2 & learner’s licence", "file"]],
    ["Request a callback", ["Request a callback", "phone"]]
  ]);
  const steps = ["cb_name", "cb_phone", "cb_course", "cb_time", "cb_ll"];
  const prompts = ["Your demo name", "10 digits starting with 000", "Choose a course", "Morning or afternoon?", "Do you have a learner’s licence?"];
  const head = panel.querySelector(".fg-chat-head");
  const mark = el("span", "fg-mark");
  mark.append(icon("wheel"));
  head.prepend(mark);
  const sub = head.querySelector(".fg-chat-sub");
  sub.textContent = "Pune driving school";
  const reset = el("button", "fg-chat-reset");
  reset.type = "button";
  reset.title = "Start a new chat";
  reset.setAttribute("aria-label", reset.title);
  reset.append(icon("reset"));
  const callBtn = el("button", "fg-chat-call-btn");
  callBtn.type = "button";
  callBtn.title = "Start live voice call";
  callBtn.setAttribute("aria-label", callBtn.title);
  callBtn.append(icon("phone"));
  head.insertBefore(callBtn, closeBtn);
  head.insertBefore(reset, closeBtn);
  closeBtn.replaceChildren(icon("close"));
  sendBtn.replaceChildren(icon("send"));
  sendBtn.setAttribute("aria-label", "Send message");
  launcher.replaceChildren(icon("chat"), "Ask FirstGear");
  const callBar = el("div", "fg-chat-callbar");
  callBar.hidden = true;
  const callTop = el("div", "fg-chat-callbar-top");
  const callDot = el("span", "fg-chat-dot");
  const callStateEl = el("strong", "fg-chat-call-state", "Ready");
  const callEq = el("span", "fg-chat-eq");
  for (let i = 0; i < 4; i++) callEq.append(document.createElement("i"));
  const callTimerEl = el("span", "fg-chat-timer", "00:00");
  callTop.append(callDot, callStateEl, callEq, callTimerEl);
  const callCaption = el("div", "fg-chat-caption");
  const callPauseTrack = el("div", "fg-chat-pause-track");
  const callPauseFill = el("div", "fg-chat-pause-fill");
  callPauseTrack.append(callPauseFill);
  const callBtns = el("div", "fg-chat-callbar-btns");
  const callMuteBtn = el("button", "fg-chat-pill", "Mute");
  callMuteBtn.type = "button";
  const callSpeakerBtn = el("button", "fg-chat-pill", "Speaker on");
  callSpeakerBtn.type = "button";
  const callInterruptBtn = el("button", "fg-chat-pill", "Interrupt");
  callInterruptBtn.type = "button";
  callInterruptBtn.hidden = true;
  const callEndBtn = el("button", "fg-chat-pill fg-chat-pill-end", "End");
  callEndBtn.type = "button";
  callBtns.append(callMuteBtn, callSpeakerBtn, callInterruptBtn, callEndBtn);
  callBar.append(callTop, callCaption, callPauseTrack, callBtns);
  head.after(callBar);
  const conversation = el("div", "fg-conversation");
  logEl.before(conversation);
  conversation.append(logEl, chipsEl);
  const status = el("div", "fg-status");
  status.setAttribute("role", "status");
  conversation.after(status);
  const progress = el("div", "fg-progress");
  progress.hidden = true;
  callBar.after(progress);
  const cancel = el("button", "fg-cancel", "Cancel");
  const back = el("button", "fg-cancel", "Back");
  back.type = "button";
  back.onclick = () => sendMessage("Back");
  cancel.type = "button";
  cancel.onclick = () => sendMessage("Cancel");
  let busy = false;

  function updateControls() {
    const step = steps.indexOf(state.flow);
    input.placeholder = prompts[step] || "Ask a question…";
    input.inputMode = step === 1 ? "tel" : "text";
    progress.hidden = step < 0;
    if (step >= 0) {
      back.hidden = step === 0;
      progress.replaceChildren("Callback · Step " + (step + 1) + " of 5", back, cancel);
      progress.style.setProperty("--done", (step + 1) * 20 + "%");
    }
    back.disabled = cancel.disabled = reset.disabled = busy;
    sendBtn.disabled = busy || !input.value.trim();
    status.textContent = busy ? "Getting your reply…" : "";
    chipsEl.hidden = busy;
  }

  function appendMessage(text, kind) {
    const bubble = el("div", "fg-msg " + kind);
    if (kind === "fg-msg-bot" && text.includes("• ") && text.includes("₹")) {
      for (const line of text.split("\n").filter(Boolean)) {
        const course = line.match(/^• (.+?): (₹[\d,.]+(?: per lesson)?) \(([^)]+)\)\. (.*)$/);
        if (!course) {
          bubble.append(el("div", "fg-line", line));
          continue;
        }
        const card = el("div", "fg-course");
        card.append(el("strong", "", course[1]), el("b", "", course[2]),
          el("small", "", course[3]), el("span", "", course[4]));
        bubble.append(card);
      }
    } else bubble.textContent = text;
    logEl.append(bubble);
    return bubble;
  }

  function renderChips(suggestions, welcome) {
    chipsEl.replaceChildren();
    chipsEl.classList.toggle("fg-topics", welcome);
    const replies = new Set(suggestions || []);
    if (!welcome && !state.flow && !replies.has("More questions")) replies.add("Main menu");
    for (const label of replies) {
      if (state.flow && label === "Cancel") continue;
      const [title, symbol] = topics.get(label) || [label];
      const btn = el("button", "fg-chat-chip");
      btn.type = "button";
      if (symbol) btn.append(icon(symbol));
      btn.append(title);
      if (welcome) btn.append(icon("next"));
      btn.onclick = () => sendMessage(label);
      chipsEl.append(btn);
    }
  }

  async function sendMessage(text, welcome = false) {
    const clean = text.trim();
    if (busy || (!clean && !welcome)) return "";
    const mine = welcome ? null : appendMessage(clean, "fg-msg-user");
    input.value = "";
    busy = true;
    updateControls();
    conversation.scrollTop = conversation.scrollHeight;
    let answer;
    let replyText = "";
    try {
      const data = await postTurn(clean);
      state = data.state || { flow: null, lead: {} };
      replyText = data.reply || "Please try again.";
      if (data.blocked && mine) mine.textContent = "Message hidden for privacy";
      answer = appendMessage(replyText, data.blocked ? "fg-msg-bot fg-msg-warn" : "fg-msg-bot");
      if (!welcome && !data.blocked && clean && data.reply) {
        history.push({ role: "user", content: clean }, { role: "assistant", content: data.reply });
        if (history.length > 10) history = history.slice(-10);
      }
      renderChips(data.blocked && state.flow ? [] : data.suggestions, welcome);
      if (!welcome) window.dispatchEvent(new CustomEvent("fg-chatbox-turn", { detail: data }));
    } catch {
      replyText = "Couldn’t reach FirstGear. Check your connection and try again.";
      answer = appendMessage(replyText, "fg-msg-bot fg-msg-warn");
      if (!input.value) input.value = clean;
      if (welcome) renderChips(Array.from(topics.keys()), true);
    } finally {
      busy = false;
      updateControls();
      if (!panel.hidden && answer) {
        const top = answer.getBoundingClientRect().top - conversation.getBoundingClientRect().top;
        conversation.scrollTop = Math.min(conversation.scrollHeight - conversation.clientHeight,
          conversation.scrollTop + top - 12);
        if (!welcome && !window.matchMedia("(pointer: coarse)").matches && !(voiceCall && voiceCall.active)) {
          input.focus();
        }
      }
    }
    return replyText;
  }

  let speakerOn = true;
  const VoiceCall = window.FirstGearVoiceCall;
  const eqBars = Array.from(callEq.querySelectorAll("i"));
  const voiceCall = VoiceCall
    ? new VoiceCall({
        pauseMs: 1150,
        onState(next, note) {
          callBar.dataset.state = next;
          callStateEl.textContent = note || next;
          const active = voiceCall.active;
          callBar.hidden = !active;
          callBtn.classList.toggle("fg-call-live", active);
          callMuteBtn.textContent = voiceCall.muted ? "Unmute" : "Mute";
          callMuteBtn.classList.toggle("active", voiceCall.muted);
          callInterruptBtn.hidden = next !== "speaking";
        },
        onCaption(text) {
          callCaption.textContent = text;
        },
        onLevel(level) {
          const weights = [0.6, 1, 0.85, 0.55];
          eqBars.forEach((b, idx) => {
            b.style.height = Math.round(4 + level * 12 * weights[idx]) + "px";
          });
        },
        onPauseProgress(pct) {
          callPauseFill.style.width = Math.round(pct * 100) + "%";
        },
        onTimer(text) {
          callTimerEl.textContent = text;
        },
        onError(msg) {
          status.textContent = msg;
        },
        onTurn: (spoken) => sendMessage(spoken, false),
      })
    : null;

  callBtn.onclick = () => {
    if (!voiceCall || !VoiceCall.isSupported()) {
      status.textContent = "Live voice calls need Chrome or Edge. You can keep typing below.";
      return;
    }
    if (voiceCall.active) voiceCall.end("Call ended");
    else voiceCall.start();
  };
  callMuteBtn.onclick = () => voiceCall?.toggleMute();
  callSpeakerBtn.onclick = () => {
    speakerOn = !speakerOn;
    callSpeakerBtn.textContent = speakerOn ? "Speaker on" : "Speaker off";
    callSpeakerBtn.classList.toggle("active", !speakerOn);
    voiceCall?.setSpeaker(speakerOn);
  };
  callInterruptBtn.onclick = () => voiceCall?.interrupt();
  callEndBtn.onclick = () => voiceCall?.end("Call ended");

  function startChat() {
    voiceCall?.end();
    initialized = true;
    state = { flow: null, lead: {} };
    history = [];
    logEl.replaceChildren();
    chipsEl.replaceChildren();
    sendMessage("", true);
  }
  function openPanel() {
    panel.hidden = false;
    launcher.setAttribute("aria-expanded", "true");
    if (!initialized) startChat();
    if (window.matchMedia("(pointer: coarse)").matches) closeBtn.focus();
    else input.focus();
  }
  function closePanel() {
    voiceCall?.end();
    panel.hidden = true;
    launcher.setAttribute("aria-expanded", "false");
    launcher.focus();
  }
  reset.onclick = startChat;
  launcher.onclick = () => panel.hidden ? openPanel() : closePanel();
  closeBtn.onclick = closePanel;
  input.addEventListener("input", updateControls);
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.hidden) closePanel();
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    sendMessage(input.value);
  });
  if (root.dataset.autoOpen === "true") openPanel();
})();
