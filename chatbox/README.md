# FirstGear Chatbox (Standalone Test Sandbox)

Isolated website chatbox built to match FirstGear's courses and rules without touching the main Django website yet. When you say **"add it to website"**, we can drop `chatbox.css`, `chatbox.js`, and the widget snippet straight into `templates/base.html` or `office/templates/office/landing.html` (backed by a CSRF-protected Django view).

## What's inside
- `assistant.py` — Offline FirstGear assistant powered directly by `core/courses.py`, with privacy guards (blocks Aadhaar/PAN/DL/card numbers) and guided callback capture into `chatbox/sandbox_leads.json`.
- `static/chatbox.css` & `static/chatbox.js` — Floating bottom-right chatbox widget (`Ask FirstGear`) styled in the Cobalt/Sky dashboard palette.
- `sandbox.html` & `server.py` — Standalone local server on **port 8010** so it won't clash with the main app on port 8000.
- `tests.py` — Unit + live HTTP integration tests (`6/6 passing`).

## Run automated tests
```powershell
.\.venv\Scripts\python.exe -m unittest chatbox.tests -v
```

## Run the live test sandbox
```powershell
.\.venv\Scripts\python.exe -m chatbox.server --port 8010
```
Then open **http://127.0.0.1:8010/** in your browser to test the chatbox live.

## Known improvements before going live
- Switch raw substring matching (`"ll "`, `"hi"`) to word-boundary regex / scored intents so phrases like *"Tell me about refresher"* or *"this is a test"* never collide.
- Check negations before `"have"` in the LL callback step (`"No, I don't have one"` currently saves as `Held`).
- Guard malformed `state["lead"] = None` in `_handle_callback_flow()`.
- Disable `.fg-chat-chip` buttons while a request is in flight and write `sandbox_leads.json` atomically.
- Pass `X-CSRFToken` when connecting `chatbox.js` to a Django endpoint.
