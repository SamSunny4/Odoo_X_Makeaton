# FirstGear Chatbox (Standalone Test Sandbox)

Isolated website chatbox built to match FirstGear's courses and rules without touching the main Django website yet. When you say **"add it to website"**, we can drop `chatbox.css`, `chatbox.js`, and the widget snippet straight into `templates/base.html` or `office/templates/office/landing.html` (backed by a CSRF-protected Django view).

## What's inside
- `assistant.py` — Offline FirstGear assistant powered directly by `core/courses.py`, with privacy guards (blocks Aadhaar/PAN/DL/card numbers) and guided callback capture into `chatbox/sandbox_leads.json`.
- `static/chatbox.css` & `static/chatbox.js` — Floating bottom-right chatbox widget (`Ask FirstGear`) styled in the Cobalt/Sky dashboard palette.
- `sandbox.html` & `server.py` — Standalone local server on **port 8010** so it won't clash with the main app on port 8000.
- `tests.py` — Unit + live HTTP integration tests (`8/8 passing`).

## Run automated tests
```powershell
.\.venv\Scripts\python.exe -m unittest chatbox.tests -v
```

## Run the live test sandbox
```powershell
.\.venv\Scripts\python.exe -m chatbox.server --port 8010
```
Then open **http://127.0.0.1:8010/** in your browser to test the chatbox live.

## Sandbox behaviour

Try “Tell me about refresher”, “3 refresher lessons” or “Car Learner and 2 extra lessons”. The assistant uses local course data and rule-based matching. The guided callback collects fictional 000 numbers and recognises negative licence answers. It validates the submitted state, guards repeated taps and replaces the JSON file atomically. Run one server on loopback. The sandbox leads endpoint is for local testing only.
