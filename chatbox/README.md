# FirstGear Chatbox (Standalone Test Sandbox)

Isolated website chatbox built to match FirstGear's courses, rules, and theme without touching the main Django website yet. When you say **"add it to website"**, we can drop `chatbox.css`, `chatbox.js`, and the widget snippet straight into `templates/base.html` or `office/templates/office/landing.html`.

## What's inside
- `assistant.py` — Offline FirstGear assistant powered directly by `core/courses.py`, with privacy guards (blocks Aadhaar/PAN/DL/card numbers) and guided callback capture.
- `static/chatbox.css` & `static/chatbox.js` — Floating bottom-right chatbox widget (`Ask FirstGear`).
- `sandbox.html` & `server.py` — Standalone local server on **port 8010** so it won't clash with the main app on port 8000.
- `tests.py` — Unit + live HTTP integration tests.

## Run automated tests
```powershell
.\.venv\Scripts\python.exe -m unittest chatbox.tests -v
```

## Run the live test sandbox
```powershell
.\.venv\Scripts\python.exe -m chatbox.server
```
Then open **http://127.0.0.1:8010/** in your browser to test the chatbox live.
