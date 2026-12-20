(function () {
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  const FILLER_END_RE = /\b(uh|um|umm|hmm|er|ah|well|like|wait|actually|so|and|but|or)$/i;

  function formatDuration(sec) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
  }

  function pickVoice() {
    const voices = window.speechSynthesis?.getVoices?.() || [];
    return (
      voices.find((v) => /^en[-_]IN$/i.test(v.lang)) ||
      voices.find((v) => /^en[-_]/i.test(v.lang)) ||
      null
    );
  }

  function cleanForSpeech(text) {
    return String(text || "")
      .replace(/[•→]/g, " ")
      .replace(/₹\s*/g, "rupees ")
      .replace(/\s*\n+\s*/g, ". ")
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  function chime(freq, ms) {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      const ctx = new AC();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.06, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + ms / 1000);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + ms / 1000);
      setTimeout(() => ctx.close().catch(() => {}), ms + 80);
    } catch {}
  }

  class LiveVoiceCall {
    constructor(opts) {
      this.onState = opts.onState || (() => {});
      this.onCaption = opts.onCaption || (() => {});
      this.onLevel = opts.onLevel || (() => {});
      this.onTimer = opts.onTimer || (() => {});
      this.onTurn = opts.onTurn || (async () => "");
      this.onError = opts.onError || (() => {});
      this.onPauseProgress = opts.onPauseProgress || (() => {});
      this.pauseMs = opts.pauseMs || 1150;
      this.maxTurnMs = opts.maxTurnMs || 25000;
      this.speechThreshold = opts.speechThreshold || 0.015;

      this.active = false;
      this.muted = false;
      this.speakerOn = true;
      this.state = "idle";
      this.recognition = null;
      this.activeUtterance = null;
      this.stream = null;
      this.audioCtx = null;
      this.meterTimer = null;
      this.pauseTimer = null;
      this.maxTimer = null;
      this.speakWatchdog = null;
      this.callTimer = null;
      this.seconds = 0;
      this.finalBuffer = "";
      this.interimBuffer = "";
      this.lastSpeechAt = 0;
      this.turnStartedAt = 0;
      this.sending = false;
      this.restarting = false;
      this.sessionId = 0;
      this.lastSpoken = "";
    }

    static isSupported() {
      return Boolean(SpeechRec);
    }

    _setState(next, note) {
      this.state = next;
      this.onState(next, note || "");
    }

    async start() {
      if (this.active) return;
      if (!SpeechRec) {
        this.onError("Live voice calls need Chrome or Edge. You can still type below.");
        this._setState("idle", "Speech input needs Chrome or Edge");
        return false;
      }
      if (window.__fgActiveVoiceCall && window.__fgActiveVoiceCall !== this) {
        window.__fgActiveVoiceCall.end("Switched to another call");
      }
      window.__fgActiveVoiceCall = this;
      this.sessionId += 1;
      this.active = true;
      this.muted = false;
      this.seconds = 0;
      this.finalBuffer = "";
      this.interimBuffer = "";
      this.sending = false;
      this._setState("connecting", "Connecting call…");
      this.onTimer("00:00");
      this.onPauseProgress(0);
      this.onCaption("");

      // Unlock speechSynthesis right inside the user's click gesture.
      try { window.speechSynthesis?.resume?.(); } catch {}
      chime(660, 120);

      this.callTimer = setInterval(() => {
        this.seconds += 1;
        this.onTimer(formatDuration(this.seconds));
      }, 1000);

      await this._startMeter();
      if (!this.active) return false;
      this._beginRecognition(this.sessionId);
      return true;
    }

    async _startMeter() {
      if (!navigator.mediaDevices?.getUserMedia) return;
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      try {
        this.stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
        if (!this.active) {
          this.stream.getTracks().forEach((t) => t.stop());
          this.stream = null;
          return;
        }
        this.audioCtx = new AC();
        await this.audioCtx.resume().catch(() => {});
        const analyser = this.audioCtx.createAnalyser();
        analyser.fftSize = 512;
        const samples = new Float32Array(analyser.fftSize);
        this.audioCtx.createMediaStreamSource(this.stream).connect(analyser);

        this.meterTimer = setInterval(() => {
          if (!this.active) return;
          if (this.muted || this.state !== "listening") {
            this.onLevel(0);
            if (this.state !== "listening") this.onPauseProgress(0);
            return;
          }
          analyser.getFloatTimeDomainData(samples);
          let sum = 0;
          for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
          const rms = Math.sqrt(sum / samples.length);
          const norm = Math.min(1, rms * 14);
          this.onLevel(norm);

          const hasText = Boolean((this.finalBuffer + this.interimBuffer).trim());
          const now = performance.now();
          if (rms >= this.speechThreshold) {
            if (hasText) this.lastSpeechAt = now;
            this.onPauseProgress(0);
          } else if (hasText && this.lastSpeechAt) {
            const quiet = now - this.lastSpeechAt;
            const threshold = this._effectivePauseMs();
            const pct = Math.min(1, quiet / threshold);
            this.onPauseProgress(pct);
            if (quiet >= threshold) {
              this._commitTurn("Pause detected — sending…");
            }
          }
        }, 70);
      } catch {
        // Proceed with SpeechRecognition alone if the mic level meter is blocked.
      }
    }

    _clearTurnTimers() {
      clearTimeout(this.pauseTimer);
      clearTimeout(this.maxTimer);
      this.pauseTimer = null;
      this.maxTimer = null;
      this.onPauseProgress(0);
    }

    _effectivePauseMs() {
      const text = (this.finalBuffer + this.interimBuffer).trim();
      return text && FILLER_END_RE.test(text) ? this.pauseMs + 750 : this.pauseMs;
    }

    _schedulePauseCommit() {
      clearTimeout(this.pauseTimer);
      this.pauseTimer = setTimeout(() => {
        if (this.active && !this.muted && this.state === "listening") {
          this._commitTurn("Pause detected — sending…");
        }
      }, this._effectivePauseMs() + 150);
    }

    _beginRecognition(sid) {
      if (!this.active || sid !== this.sessionId || this.muted || this.sending) return;
      this._stopRecognition();
      this.finalBuffer = "";
      this.interimBuffer = "";
      this.lastSpeechAt = 0;
      this.turnStartedAt = performance.now();
      this.onCaption("");
      this.onPauseProgress(0);

      let rec;
      try {
        rec = new SpeechRec();
      } catch {
        this.onError("Could not start microphone recognition.");
        this.end();
        return;
      }
      this.recognition = rec;
      rec.lang = "en-IN";
      rec.continuous = true;
      rec.interimResults = true;
      rec.maxAlternatives = 1;

      rec.onstart = () => {
        if (!this.active || sid !== this.sessionId || this.muted || this.sending) return;
        this._setState("listening", "Listening… pause briefly to send");
      };

      rec.onresult = (event) => {
        if (!this.active || sid !== this.sessionId || this.muted || this.sending) return;
        let finalText = "";
        let interim = "";
        for (let i = 0; i < event.results.length; i++) {
          const piece = event.results[i][0]?.transcript || "";
          if (event.results[i].isFinal) finalText += piece + " ";
          else interim += piece;
        }
        this.finalBuffer = finalText;
        this.interimBuffer = interim;
        const combined = (finalText + interim).trim();
        this.onCaption(combined);
        if (combined) {
          this.lastSpeechAt = performance.now();
          this._schedulePauseCommit();
          if (!this.maxTimer) {
            this.maxTimer = setTimeout(() => this._commitTurn("Sending…"), this.maxTurnMs);
          }
        }
      };

      rec.onerror = (event) => {
        if (!this.active || sid !== this.sessionId) return;
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          this.onError("Allow microphone access in your browser, or type below.");
          this.end();
          return;
        }
        if (event.error === "aborted" || event.error === "no-speech") {
          return;
        }
        this.onError("Mic issue (" + event.error + "). Reconnecting…");
      };

      rec.onend = () => {
        if (!this.active || sid !== this.sessionId || this.muted || this.sending) return;
        const leftover = (this.finalBuffer + this.interimBuffer).trim();
        if (leftover && !this.restarting) {
          this._commitTurn("Sending…");
          return;
        }
        if (this.state === "listening") {
          setTimeout(() => {
            if (this.active && sid === this.sessionId && !this.muted && !this.sending) {
              this._beginRecognition(sid);
            }
          }, 180);
        }
      };

      try {
        rec.start();
      } catch {
        setTimeout(() => {
          if (this.active && sid === this.sessionId && !this.muted && !this.sending) {
            this._beginRecognition(sid);
          }
        }, 300);
      }
    }

    _stopRecognition() {
      this._clearTurnTimers();
      if (this.recognition) {
        const rec = this.recognition;
        this.recognition = null;
        rec.onresult = null;
        rec.onend = null;
        rec.onerror = null;
        try { rec.abort(); } catch {}
      }
    }

    async _commitTurn(label) {
      if (!this.active || this.sending) return;
      const text = (this.finalBuffer + this.interimBuffer).trim();
      this.finalBuffer = "";
      this.interimBuffer = "";
      if (!text) return;
      const sid = this.sessionId;
      this.sending = true;
      this.restarting = true;
      this._stopRecognition();
      this.restarting = false;
      this.onLevel(0);
      this.onCaption(text);
      this._setState("thinking", label || "Thinking…");

      let reply = "";
      try {
        reply = (await this.onTurn(text)) || "";
      } catch {
        reply = "";
      } finally {
        this.sending = false;
      }

      if (!this.active || sid !== this.sessionId) return;
      this.onCaption("");
      if (reply && this.speakerOn) {
        this.speak(reply, { resumeAfter: true });
      } else if (!this.muted) {
        this._beginRecognition(sid);
      } else {
        this._setState("muted", "Muted · tap Unmute to talk");
      }
    }

    stopSpeaking() {
      clearTimeout(this.speakWatchdog);
      this.speakWatchdog = null;
      this.activeUtterance = null;
      try { window.speechSynthesis?.cancel(); } catch {}
    }

    speak(text, { resumeAfter = false } = {}) {
      const spoken = cleanForSpeech(text);
      if (!spoken) {
        if (resumeAfter && this.active && !this.muted) this._beginRecognition(this.sessionId);
        return;
      }
      this.lastSpoken = spoken;
      if (!window.speechSynthesis || typeof SpeechSynthesisUtterance === "undefined") {
        if (resumeAfter && this.active && !this.muted) this._beginRecognition(this.sessionId);
        return;
      }
      const sid = this.sessionId;
      this.stopSpeaking();
      if (this.active) this._setState("speaking", "Speaking… tap Interrupt to chime in");

      const finish = () => {
        clearTimeout(this.speakWatchdog);
        this.speakWatchdog = null;
        this.activeUtterance = null;
        if (this.active && sid === this.sessionId && (resumeAfter || this.muted)) {
          if (this.muted) this._setState("muted", "Muted · tap Unmute to talk");
          else setTimeout(() => {
            if (this.active && sid === this.sessionId && !this.muted && !this.sending) {
              this._beginRecognition(sid);
            }
          }, 260);
        } else if (!this.active) {
          this._setState("idle", "Ready");
        }
      };

      setTimeout(() => {
        if (sid !== this.sessionId && this.active) return;
        try {
          window.speechSynthesis.resume?.();
          const u = new SpeechSynthesisUtterance(spoken);
          const voice = pickVoice();
          if (voice) u.voice = voice;
          u.lang = voice?.lang || "en-IN";
          u.rate = 1.02;
          u.onend = finish;
          u.onerror = finish;
          this.activeUtterance = u;
          window.speechSynthesis.speak(u);
          // Safety watchdog in case Chrome silently drops utterance.onend.
          const maxWait = Math.min(35000, Math.max(4500, spoken.length * 95));
          this.speakWatchdog = setTimeout(finish, maxWait);
        } catch {
          finish();
        }
      }, 45);
    }

    interrupt() {
      if (!this.active) return;
      this.stopSpeaking();
      this.muted = false;
      this.sending = false;
      this._beginRecognition(this.sessionId);
    }

    toggleMute() {
      if (!this.active) return false;
      this.muted = !this.muted;
      if (this.muted) {
        this._stopRecognition();
        this.onLevel(0);
        this.onCaption("");
        this._setState("muted", "Muted · tap Unmute to talk");
      } else {
        this.stopSpeaking();
        this._beginRecognition(this.sessionId);
      }
      return this.muted;
    }

    setSpeaker(on) {
      this.speakerOn = Boolean(on);
      if (!this.speakerOn && this.state === "speaking") {
        this.stopSpeaking();
        if (this.active && !this.muted) this._beginRecognition(this.sessionId);
      }
    }

    replay() {
      if (this.lastSpoken) {
        this.speak(this.lastSpoken, { resumeAfter: this.active && !this.muted });
      }
    }

    end(note) {
      const wasActive = this.active;
      this.active = false;
      this.muted = false;
      this.sending = false;
      this.sessionId += 1;
      clearInterval(this.callTimer);
      clearInterval(this.meterTimer);
      this.callTimer = null;
      this.meterTimer = null;
      this._stopRecognition();
      this.stopSpeaking();
      if (this.stream) {
        this.stream.getTracks().forEach((t) => t.stop());
        this.stream = null;
      }
      if (this.audioCtx) {
        this.audioCtx.close().catch(() => {});
        this.audioCtx = null;
      }
      this.onLevel(0);
      this.onCaption("");
      this.onPauseProgress(0);
      if (window.__fgActiveVoiceCall === this) window.__fgActiveVoiceCall = null;
      if (wasActive) chime(440, 110);
      this._setState("idle", note || "Call ended");
    }
  }

  if (window.speechSynthesis && "onvoiceschanged" in window.speechSynthesis) {
    window.speechSynthesis.onvoiceschanged = () => pickVoice();
  }

  window.FirstGearVoiceCall = LiveVoiceCall;
})();
