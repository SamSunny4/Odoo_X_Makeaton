"""Offline-capable FirstGear chatbox engine with privacy guards and callback capture."""

from __future__ import annotations

import json
import threading
import tempfile
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.courses import COURSES  # noqa: E402

EXTRA_LESSON_RUPEES = 450
FREE_CANCEL_HOURS = 3
SCHOOL_HOURS = "06:00 to 20:00 (6 AM – 8 PM)"
DEFAULT_LEADS_PATH = Path(__file__).resolve().parent / "sandbox_leads.json"

# Mirror office/validators.py patterns without requiring Django setup in standalone mode.
SENSITIVE_PATTERNS = (
    re.compile(r"\b[0-9]{4}[\s-]?[0-9]{4}[\s-]?[0-9]{4}\b", re.ASCII),
    re.compile(r"\b[A-Za-z]{5}[0-9]{4}[A-Za-z]\b", re.ASCII),
    re.compile(r"\b[A-Za-z]{2}[\s-]?[0-9]{2}[\s-]?(?:19|20)[0-9]{2}[0-9]{7}\b", re.ASCII),
    re.compile(r"\b[A-Za-z]{2}[0-9]{13}\b", re.ASCII),
    re.compile(r"(?<![0-9])(?:[0-9][\s-]?){12,18}[0-9](?![0-9])", re.ASCII),
)

PHONE_ALLOWED_RE = re.compile(r"^[0-9+\-\s()]{7,20}$", re.ASCII)

QUICK_REPLIES_HOME = [
    "Compare all courses",
    "Which course includes a licence?",
    "Timings & cancellation rule",
    "Form 2 & learner's licence",
    "Request a callback",
]


def _rupees_text(paise: int) -> str:
    whole, frac = divmod(abs(paise), 100)
    sign = "-" if paise < 0 else ""
    suffix = f".{frac:02d}" if frac else ""
    return f"{sign}₹{whole:,}{suffix}"


def contains_sensitive_id(text: str) -> bool:
    cleaned = (text or "").strip()
    return any(pattern.search(cleaned) for pattern in SENSITIVE_PATTERNS)


def normalize_demo_phone(raw: str) -> str | None:
    text = (raw or "").strip()
    if contains_sensitive_id(text) or not PHONE_ALLOWED_RE.match(text):
        return None
    digits = re.sub(r"\D", "", text)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) != 10 or not digits.startswith("000"):
        return None
    return digits


def _course_summary(code: str) -> str:
    c = COURSES[code]
    unit = "lesson" if c["included"] == 1 else "lessons"
    suffix = " per lesson" if code == "refresh" else ""
    return (
        f"• {c['label']}: {_rupees_text(c['price_paise'])}{suffix} "
        f"({c['included']} {unit} × {c['minutes']} min). {c['inclusions']}"
    )


def _detect_course_code(text: str) -> str | None:
    low = text.lower()
    if any(k in low for k in ("two", "scooter", "scooty", "bike", "2 wheeler", "2-wheeler")):
        return "two"
    if any(k in low for k in ("plus", "car +", "car and licence", "car and license", "with licence", "with license", "rto test")):
        return "plus"
    if any(k in low for k in ("refresh", "already have a licence", "already have licence", "licence holder", "license holder")):
        return "refresh"
    if re.search(r"\b(car|four wheeler|4 wheeler)\b", low):
        return "car"
    return None


_lead_lock = threading.Lock()


def _save_sandbox_lead(lead: dict, leads_path: Path = DEFAULT_LEADS_PATH) -> None:
    with _lead_lock:
        leads = json.loads(leads_path.read_text(encoding="utf-8")) if leads_path.exists() else []
        if not isinstance(leads, list):
            raise ValueError("Invalid lead store")
        leads.append(lead)
        with tempfile.NamedTemporaryFile(dir=leads_path.parent, delete=False, mode="w", encoding="utf-8") as file:
            json.dump(leads, file, indent=2, ensure_ascii=False)
        Path(file.name).replace(leads_path)


def _valid_state(state):
    fields = ("name", "phone", "course_code", "preferred_time")
    steps = ("cb_name", "cb_phone", "cb_course", "cb_time", "cb_ll")
    if not isinstance(state, dict) or state.get("flow") not in steps:
        return _new_state()
    lead = state.get("lead")
    if not isinstance(lead, dict):
        return _new_state()
    required = fields[:steps.index(state["flow"])]
    if any(not isinstance(lead.get(k), str) for k in required):
        return _new_state()
    data = {k: lead[k] for k in required}
    if ("name" in data and (not 2 <= len(data["name"]) <= 100 or contains_sensitive_id(data["name"]))
            or "phone" in data and not normalize_demo_phone(data["phone"])
            or "course_code" in data and data["course_code"] not in COURSES
            or "preferred_time" in data and data["preferred_time"] not in ("Morning", "Afternoon")):
        return _new_state()
    return {"flow": state["flow"], "lead": data}


def _new_state() -> dict:
    return {"flow": None, "lead": {}}


def _handle_callback_flow(user_text: str, state: dict, leads_path: Path) -> tuple[str, dict, list[str]]:
    low = user_text.strip().lower()
    if low in {"cancel", "stop", "exit", "nevermind", "never mind"}:
        return (
            "No problem — I've cancelled that callback form. Ask me anything else about FirstGear courses or rules.",
            _new_state(),
            QUICK_REPLIES_HOME,
        )

    step = state["flow"]
    lead = dict(state.get("lead", {}))

    if step == "cb_name":
        if len(user_text.strip()) < 2:
            return ("Please share a short name (at least 2 letters), or type 'cancel'.", state, ["Cancel"])
        lead["name"] = user_text.strip()[:100]
        return (
            f"Thanks, {lead['name']}. What 10-digit demo phone number should our office call? (Use a fictional number starting with 000, e.g. 0000000817.)",
            {"flow": "cb_phone", "lead": lead},
            ["0000000817", "Cancel"],
        )

    if step == "cb_phone":
        phone = normalize_demo_phone(user_text)
        if not phone:
            return (
                "Please enter a valid 10-digit synthetic phone number (for demo use a number starting with 000, e.g. 0000000817).",
                state,
                ["0000000817", "Cancel"],
            )
        lead["phone"] = phone
        return (
            "Which course are you interested in?",
            {"flow": "cb_course", "lead": lead},
            [COURSES[k]["label"] for k in ("two", "car", "plus", "refresh")],
        )

    if step == "cb_course":
        code = _detect_course_code(user_text)
        if not code:
            return (
                "Please pick one of our 4 courses: Two-Wheeler, Car Learner, Car + Licence, or Refresher.",
                state,
                [COURSES[k]["label"] for k in ("two", "car", "plus", "refresh")],
            )
        lead["course_code"] = code
        return (
            f"Got it — {COURSES[code]['label']}. Do you prefer Morning or Afternoon lessons?",
            {"flow": "cb_time", "lead": lead},
            ["Morning", "Afternoon"],
        )

    if step == "cb_time":
        if "morn" in low:
            lead["preferred_time"] = "Morning"
        elif "after" in low or "even" in low:
            lead["preferred_time"] = "Afternoon"
        else:
            return ("Please choose Morning or Afternoon.", state, ["Morning", "Afternoon"])
        return (
            "Do you already hold a valid Learner's Licence (LL)?",
            {"flow": "cb_ll", "lead": lead},
            ["Yes, I have an LL", "No, need Form 2"],
        )

    if step == "cb_ll":
        if re.search(r"\b(no|not|never|need|pending|don['’]?t|haven['’]?t|expired)\b", low):
            lead["has_ll"] = False
        elif re.search(r"\b(yes|have|held|hold)\b", low):
            lead["has_ll"] = True
        else:
            return (
                "Please reply Yes or No — do you already have a Learner's Licence?",
                state,
                ["Yes, I have an LL", "No, need Form 2"],
            )

        lead["source"] = "call"
        lead["captured_at"] = datetime.now().isoformat(timespec="seconds")
        try:
            _save_sandbox_lead(lead, leads_path=leads_path)
        except (OSError, ValueError):
            return ("Could not save. Check the local lead file and retry.", state, ["Cancel"])

        ll_note = "Held" if lead["has_ll"] else "Pending (you can download blank Form 2 on /register/)"
        course = COURSES[lead["course_code"]]
        summary = (
            f"Saved your callback request in the test sandbox (not yet in the live database):\n"
            f"• Name: {lead['name']}\n"
            f"• Phone: {lead['phone']}\n"
            f"• Course: {course['label']} ({_rupees_text(course['price_paise'])})\n"
            f"• Preferred time: {lead['preferred_time']}\n"
            f"• Learner's licence: {ll_note}\n\n"
            "Our office team calls back manually — no automated calls or charges are created."
        )
        return (summary, _new_state(), QUICK_REPLIES_HOME)

    return ("Let's start over. What can I help you with?", _new_state(), QUICK_REPLIES_HOME)


def reply_to_message(
    message: str,
    state: dict | None = None,
    *,
    leads_path: Path = DEFAULT_LEADS_PATH,
) -> dict:
    """Process one chatbox turn and return {'reply', 'state', 'suggestions', 'blocked'}."""
    text = (message or "").strip()
    state = _valid_state(state)

    if not text:
        return {
            "reply": "Hi! Ask me about FirstGear courses, fees, timings, Form 2, or request a callback.",
            "state": state,
            "suggestions": QUICK_REPLIES_HOME,
            "blocked": False,
        }

    if len(text) > 500:
        return {
            "reply": "Please keep your message under 500 characters.",
            "state": state,
            "suggestions": QUICK_REPLIES_HOME,
            "blocked": True,
        }

    if contains_sensitive_id(text):
        return {
            "reply": (
                "Privacy check: please do not enter Aadhaar, PAN, driving licence, or bank/card numbers here. "
                "Use fictional examples in this sandbox."
            ),
            "state": state,
            "suggestions": ["Request a callback", "Compare all courses"],
            "blocked": True,
        }

    if state.get("flow"):
        reply, next_state, suggestions = _handle_callback_flow(text, state, leads_path)
        return {
            "reply": reply,
            "state": next_state,
            "suggestions": suggestions,
            "blocked": False,
        }

    low = text.lower()

    if any(k in low for k in ("callback", "call back", "call me", "enquir", "join", "trial", "sign up")):
        return {
            "reply": (
                "I can record a callback request for our Pune office team (trial requests don't charge you or lock a slot).\n"
                "First, what name should we put on the enquiry? (Use a fictional name in demo.)"
            ),
            "state": {"flow": "cb_name", "lead": {}},
            "suggestions": ["Aarav Kulkarni", "Cancel"],
            "blocked": False,
        }

    code = _detect_course_code(text)
    if code and "compare" not in low and not re.search(r"\b(book|cancel|reschedule|pickup|pay|card|timings)\b", low):
        extras = re.search(r"\b([0-9]{1,2})\s+(extra|refresher)", low)
        estimate = ""
        if extras:
            qty = int(extras[1])
            total = 70000 * qty if code == "refresh" else COURSES[code]["price_paise"] + 45000 * qty
            estimate = f"\nEstimated total for your request: {_rupees_text(total)}."
        return {"reply": _course_summary(code) + estimate, "state": state, "blocked": False,
                "suggestions": ["Compare all courses", "Request a callback", "Timings & cancellation rule"]}

    if any(k in low for k in ("compare", "all course", "courses", "price", "fee", "cost", "how much")):
        lines = ["Here are FirstGear Pune's 4 courses:"]
        for code in ("two", "car", "plus", "refresh"):
            lines.append(_course_summary(code))
        lines.append(
            f"\nExtra practical lessons (for non-refresher courses) are ₹{EXTRA_LESSON_RUPEES} per lesson."
        )
        return {
            "reply": "\n".join(lines),
            "state": state,
            "suggestions": ["Which course includes a licence?", "Request a callback", "Timings & cancellation rule"],
            "blocked": False,
        }

    if any(k in low for k in ("which course", "car +", "rto", "test day", "include a licence", "includes a licence")):
        return {
            "reply": (
                f"{_course_summary('plus')}\n\n"
                f"If you already plan to handle RTO paperwork yourself, Car Learner ({_rupees_text(COURSES['car']['price_paise'])}) covers the same 20 driving lessons, pickup, theory, and 4 simulator sessions."
            ),
            "state": state,
            "suggestions": ["Request a callback", "Form 2 & learner's licence", "Compare all courses"],
            "blocked": False,
        }

    if re.search(r"\b(form 2|ll|sarathi|expiry|validity|valid|30 days?|6 months?|learner['’]?s licen[cs]e)\b", low):
        return {
            "reply": (
                "Learner's licence (LL) rules at FirstGear:\n"
                "• Don't have an LL yet? Choose 'No' on /register/ to download a blank Form 2 PDF to fill by hand, or register while pending.\n"
                "• Test eligibility starts 30 days after LL issue date.\n"
                "• LL validity is 6 calendar months (school reminders only — not RTO approval). Staff verify ID, address proof, and photo in person and review fictional samples in the learning centre."
            ),
            "state": state,
            "suggestions": ["Request a callback", "Compare all courses"],
            "blocked": False,
        }

    if any(k in low for k in ("timing", "hour", "open", "close", "cancel", "resched", "breakdown", "late")):
        return {
            "reply": (
                f"• School hours: {SCHOOL_HOURS} daily (Morning or Afternoon preferences).\n"
                f"• Cancellation rule: Free if cancelled at least {FREE_CANCEL_HOURS} hours before lesson start. Cancelling under {FREE_CANCEL_HOURS} hours marks the lesson as used.\n"
                "• Breakdowns / school disruptions: Your credit stays reserved and the office reassigns another car using our equalisation ranking."
            ),
            "state": state,
            "suggestions": ["Woman instructor option?", "Compare all courses", "Request a callback"],
            "blocked": False,
        }

    if any(k in low for k in ("woman", "female", "lady", "pickup", "home pickup", "area")):
        return {
            "reply": (
                "• Home pickup is included with Car Learner and Car + Licence courses (enter your pickup area on registration).\n"
                "• On /register/, selecting Female or Prefer not to say unlocks an optional 'Prefer woman instructor' checkbox for staff to confirm."
            ),
            "state": state,
            "suggestions": ["Compare all courses", "Request a callback"],
            "blocked": False,
        }

    if any(k in low for k in ("whatsapp", "book", "pay", "upi", "cash", "card", "installment")):
        return {
            "reply": (
                "• Payments: Staff record Cash, Card, or UPI once you enrol (partial payments are supported).\n"
                "• Slot booking & WhatsApp: Enrolled learners can book from My schedule. This sandbox cannot book slots or send WhatsApp messages."
            ),
            "state": state,
            "suggestions": ["Request a callback", "Compare all courses"],
            "blocked": False,
        }

    matched_code = _detect_course_code(text)
    if matched_code:
        return {
            "reply": (
                f"{_course_summary(matched_code)}\n\n"
                "Would you like to request a callback or compare the other courses?"
            ),
            "state": state,
            "suggestions": ["Request a callback", "Compare all courses", "Timings & cancellation rule"],
            "blocked": False,
        }

    if re.search(r"\b(hi|hello|hey|namaste)\b", low):
        return {
            "reply": "Hello! Welcome to FirstGear Driving School (Pune). How can I help you today?",
            "state": state,
            "suggestions": QUICK_REPLIES_HOME,
            "blocked": False,
        }

    return {
        "reply": (
            "I can help with FirstGear's 4 courses & fees, timings (6 AM–8 PM), the 3-hour cancellation rule, "
            "Form 2 / learner's licence rules, home pickup, or recording a callback request. What would you like to check?"
        ),
        "state": state,
        "suggestions": QUICK_REPLIES_HOME,
        "blocked": False,
    }
