# FirstGear Chatbox (Standalone Test Sandbox)

The standalone sandbox and the landing page use the same rule-based assistant. The sandbox saves callbacks locally. The landing page sends them to the school office.

## Conversation memory

Ask about Car Learner, then try “How much?”, “With 2 extra lessons?” and “Is pickup included?”. Ask “What about a scooter?” to carry the pickup question over to the Two-Wheeler course.

The widget keeps the current course, topic and unfinished callback fields in memory. A side question pauses the form. Use **Back** to correct a field or **Cancel** to abandon the request. Starting a new chat or refreshing the page clears this context. Previously submitted callbacks remain saved.

## What's inside
- `assistant.py` — Offline FirstGear assistant powered directly by `core/courses.py`, with privacy guards (blocks Aadhaar/PAN/DL/card numbers) and guided callback capture into `chatbox/sandbox_leads.json`.
- `static/chatbox.css` and `static/chatbox.js` — The Ask FirstGear widget offers quick replies for lesson credits, instructor selection, fees and cancellations. **More questions** opens the rest of the FAQ.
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
