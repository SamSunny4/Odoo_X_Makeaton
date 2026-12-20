# FirstGear voice receptionist

FirstGear supports AI voice calling in two ways:
1. **Website Call button (in-page AI Call UI or direct dialer):** Copy [.env.example](../.env.example) to `.env` in the repository root (gitignored) and paste your `GEMINI_API_KEY` and `FIRSTGEAR_SCHOOL_PHONE`.
   - When `GEMINI_API_KEY` is set, the **Call AI** buttons on the landing page open the hands-free **FirstGear AI Call** screen (`POST /call/`, using `chatbox/static/voice_call.js` with `SpeechRecognition` + `speechSynthesis`, automatic `1.15s` pause detection + `+750 ms` filler-word grace, call timer, equalizer, mute/speaker/interrupt controls, Gemini/Python hybrid routing via `office/ai_brain.py` with live non-PII fleet/curriculum context and structured JSON lead extraction, and **Save callback request** directly into `db.sqlite3`).
   - *Note:* Callers must click **Save callback request** to write the `Learner(source="call")` and due-today `Callback` row; auto-extraction fills demo `000xxxxxxx` phone numbers only, while any valid 10-digit phone typed into the form saves cleanly.
   - When `GEMINI_API_KEY` is blank, the **Call** buttons open the device's default phone dialer (`tel:` link) for `FIRSTGEAR_SCHOOL_PHONE`.
   - Optional `GEMINI_MODEL` overrides the default `gemini-2.5-flash-lite`. Never commit `.env` or put API keys in browser JavaScript.
2. **Standalone Colab notebook:** [Upload the standalone notebook](firstgear_ai_calling_colab.ipynb) to [Google Colab](https://colab.research.google.com/). It runs inside the notebook output area without a public server or automatic lead import.

## Start a demo

1. Choose **File → Upload notebook**. A GPU runtime is preferable when available. The CPU path uses a smaller speech model.
2. Optionally enable a **GEMINI_API_KEY** secret in Colab for open-ended questions. Common questions work without a key. Leave **load_local_qwen** checked for local generation. Uncheck it before launching to save the model download on a constrained runtime.
3. Choose **Runtime → Run all**. After the install and unpack steps, text questions work while models load. Wait for the mic status to show a model and device before speaking. If the runtime is disconnected, reconnect and rerun the notebook.
4. Use Chrome, allow microphone access and tap **Speak** once per turn. Pause for about 0.8 seconds to submit. **Stop & send** works in a noisy room. Each recording is capped at 20 seconds. If microphone permission is unavailable, type or upload a short audio recording up to 4 MB.
5. Try “How much is Car Learner?”, “Do you offer pickup?” and “I want a trial.” Try the fictional details **Test Caller**, **0001234567**, **Car plus Licence**, **Morning**, **Yes**. Type the number if transcription drops leading zeros.
6. Expand **Review & save callback**. Correct any guesses and confirm every field before saving. Rerun the last cell to download JSON or CSV. Download before disconnecting. **New call** clears the conversation and form while retaining saved records in the runtime.

## What runs where

| Stage | Normal path | Recovery |
| --- | --- | --- |
| Listening | Browser silence detection, English Faster Whisper with beam size 1 and voice activity detection | GPU base.en, then CPU tiny.en, then typed input |
| Common questions | Local course data and prepared answers, with background voice caching | Text remains available even if optional packages fail |
| Other questions | Optional Gemini 3.5 Flash Lite with recent conversation context | One transient retry within the caller's time budget, then local Qwen2.5 0.5B if ready, then office handoff |
| Speaking | Edge TTS in Indian English, streamed as MP3 on compatible browsers | Buffered playback on other browsers, browser speech when available after network failure, transcript always shown |
| Callback | Rule-based suggestions from caller turns, editable form, server-side validation | Reject invalid fields, deduplicate identical records, cap the batch at 50 |

Use fictional data only. Microphone audio goes to the Colab runtime for transcription. If enabled, Gemini can receive questions and recent context. Edge TTS receives prepared phrases during warmup and reply text when voice is enabled. Browser speech may use an online provider. Pattern checks cannot detect every identifier. Review generated answers and never promise a confirmed slot, licence or payment.

## Check speed before judging

Warm up once, then ask the same question by microphone five times. Compare a course question with a question requiring a model. **Text** measures submission to visible reply, including notebook round trips. **Recognition** and **Answer** are Python processing times. **First audio** starts at submission and ends when playback begins. These measurements exclude the recording and silence wait. Aim for under three seconds on warm FAQ turns. Hardware, network latency, browser autoplay and free runtime availability vary.

If audio is blocked, press Play. Disable voice for a text-only demo. Recheck the engine status after a fresh runtime. Colab can reclaim free runtimes. See the [Colab FAQ](https://research.google.com/colaboratory/faq.html) and [notebook callbacks](https://colab.research.google.com/notebooks/snippets/advanced_outputs.ipynb).

## Maintain the notebook

Edit the Python files, `prompt.txt`, `requirements.txt` or `call.html` here. The builder embeds those sources in the notebook. The standard Colab runtime supplies PyTorch and NumPy. From the repository root run the following commands in PowerShell.

```powershell
Set-Location ai_calling
..\.venv\Scripts\python.exe build_notebook.py
..\.venv\Scripts\python.exe -m unittest test_call
```

Tests use simulated external services. They verify the packaged notebook, routing, fallback, redaction and export without downloading models or contacting an API.
