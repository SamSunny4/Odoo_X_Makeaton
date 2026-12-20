"""Offline-capable FirstGear chatbox engine with privacy guards and callback capture."""

from __future__ import annotations

import json
import threading
import tempfile
import re
import sys
from datetime import datetime
from typing import Callable

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.courses import COURSES  # noqa: E402

EXTRA_LESSON_RUPEES = 450
FREE_CANCEL_HOURS = 3
SCHOOL_HOURS = "06:00 to 20:00 (6 AM – 8 PM)"
FALLBACK_REPLY = (
    "I can help with course fees, lesson credits, pickup, instructors and test preparation. "
    "What would you like to check?"
)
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
    "How do credits work?",
    "Choose an instructor",
    "Timings & cancellation rule",
    "More questions",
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


def _course_summary(code: str, courses) -> str:
    c = courses[code]
    unit = "lesson" if c["included"] == 1 else "lessons"
    suffix = " per lesson" if code == "refresh" else ""
    return (
        f"• {c['label']}: {_rupees_text(c['price_paise'])}{suffix} "
        f"({c['included']} {unit} × {c['minutes']} min). {c['inclusions']}"
    )


def _detect_course_code(text: str, courses=COURSES) -> str | None:
    low = text.lower()
    for code, course in courses.items():
        if low == course["label"].lower():
            return code
    if re.search(r"\b(?:(?:two|2)[ -]?wheeler|scooter|scooty|bike|motorcycle)\b", low):
        return "two"
    if re.search(r"\bcar\s*\+|\b(?:car (?:and|plus)|with) (?:a )?licen[cs]e\b|\bcar plus\b|^(?:what about |and )?plus\??$", low):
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
    result = _callback_state(state)
    if isinstance(state, dict):
        code = state.get("course")
        if isinstance(code, str) and code in COURSES:
            result["course"] = code
        if state.get("topic") in ("price", "length", "pickup", "extra", "includes", "credits", "instructor"):
            result["topic"] = state["topic"]
    return result


def _callback_state(state):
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
            or "preferred_time" in data and data["preferred_time"] not in ("Morning", "Afternoon", "Evening")):
        return _new_state()
    return {"flow": state["flow"], "lead": data}


def _new_state() -> dict:
    return {"flow": None, "lead": {}}


def _handle_callback_flow(
    user_text: str,
    state: dict,
    leads_path: Path,
    on_save_lead: Callable[[dict], None] | None = None,
    *, courses,
) -> tuple[str, dict, list[str]]:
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
            [courses[k]["label"] for k in ("two", "car", "plus", "refresh")],
        )

    if step == "cb_course":
        code = _detect_course_code(user_text, courses)
        if not code:
            return (
                "Please pick one of our 4 courses: Two-Wheeler, Car Learner, Car + Licence, or Refresher.",
                state,
                [courses[k]["label"] for k in ("two", "car", "plus", "refresh")],
            )
        lead["course_code"] = code
        return (
            f"Got it — {courses[code]['label']}. Do you prefer Morning, Afternoon, or Evening lessons?",
            {"flow": "cb_time", "lead": lead},
            ["Morning", "Afternoon", "Evening"],
        )

    if step == "cb_time":
        if "morn" in low:
            lead["preferred_time"] = "Morning"
        elif "even" in low:
            lead["preferred_time"] = "Evening"
        elif "after" in low:
            lead["preferred_time"] = "Afternoon"
        else:
            return ("Please choose Morning, Afternoon, or Evening.", state, ["Morning", "Afternoon", "Evening"])
        return (
            "Do you already hold a valid Learner's Licence (LL)?",
            {"flow": "cb_ll", "lead": lead},
            ["Yes, I have an LL", "No, need Form 2"],
        )

    if step == "cb_ll":
        if re.search(r"^(?:no\b|not yet\b|never\b|pending\b|expired\b|(?:i )?(?:need|don['’]?t|haven['’]?t|do not)\b)", low):
            lead["has_ll"] = False
        elif re.search(r"^(?:yes\b|held$|(?:i )?(?:already )?(?:have|hold) (?:an? |my )?(?:valid )?(?:ll|learner['’]?s? licen[cs]e|one)\b)", low):
            lead["has_ll"] = True
        else:
            return (
                "Please reply Yes or No — do you already have a Learner's Licence?",
                state,
                ["Yes, I have an LL", "No, need Form 2"],
            )

        lead["source"] = "call" if on_save_lead is None else "web"
        lead["captured_at"] = datetime.now().isoformat(timespec="seconds")
        try:
            if on_save_lead is not None:
                on_save_lead(lead)
            else:
                _save_sandbox_lead(lead, leads_path=leads_path)
        except (OSError, ValueError):
            msg = (
                "Could not save. Check the local lead file and retry."
                if on_save_lead is None
                else "Could not save your callback request right now. Please try again or use the callback form."
            )
            return (msg, state, ["Cancel"])

        ll_note = "Held" if lead["has_ll"] else "Pending (you can download blank Form 2 on /register/)"
        course = courses[lead["course_code"]]
        header = (
            "Saved your callback request in the test sandbox (not yet in the live database):"
            if on_save_lead is None
            else "Saved your callback request for our office team:"
        )
        summary = (
            f"{header}\n"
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
    courses=COURSES,
    extra_paise=EXTRA_LESSON_RUPEES * 100,
    cancel_hours=FREE_CANCEL_HOURS,
    combo_paise=0,
    leads_path: Path = DEFAULT_LEADS_PATH,
    on_save_lead: Callable[[dict], None] | None = None,
) -> dict:
    """Process one chatbox turn and return {'reply', 'state', 'suggestions', 'blocked'}."""
    text = (message or "").strip()
    state = _valid_state(state)

    if not text:
        return {
            "reply": "Hi! I can help you choose a course, understand lesson credits or find an instructor. What would you like to know?",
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
                "Please use fictional details in this demo."
            ),
            "state": state,
            "suggestions": ["Request a callback", "Compare all courses"],
            "blocked": True,
        }

    low = text.casefold().strip(" .!?")
    if low in {"reset", "start over", "new chat", "forget everything"}:
        return _answer(_new_state(), "Let’s start again. What would you like to know?", QUICK_REPLIES_HOME)

    if state.get("flow"):
        step = state["flow"]
        if low in {"back", "go back", "previous"}:
            index = list(PROMPTS).index(step)
            if not index:
                return _answer(_new_state(), "Callback cancelled.", QUICK_REPLIES_HOME)
            state["flow"] = list(PROMPTS)[index - 1]
            return _resume(_valid_state(state), courses)
        if low in {"cancel", "stop", "exit", "nevermind", "never mind", "cancel callback"}:
            return _answer(_new_state(), "Callback cancelled. No request was saved.", QUICK_REPLIES_HOME)

        # A question must never be mistaken for consent or a callback field.
        ll_answer = step == "cb_ll" and re.match(r"^(yes|no|not|never|pending|expired)\b", low)
        question = ("?" in text or re.match(
            r"^(who|what|how|when|where|why|which|is|are|can|does|do|will|tell me|compare)\b", low
        ) or re.search(r"\b(fees?|cost|price|pickup|timings?|credits?|refund|instructor|hours|extra|form 2|cancellation)\b", low))
        if step == "cb_name" and (_detect_course_code(text, courses) or re.search(r"\b(?:callback|booking|trial|licen[cs]e|quiz)\b", low)):
            question = True
        if question and ("?" in text or not ll_answer):
            context = _new_state()
            context["course"] = state["lead"].get("course_code") or state.get("course")
            if step == "cb_ll" and re.search(r"\b(?:one|have it|need it|without it)\b", low):
                text = "Learner’s licence"
            side = _faq(text, context, courses, extra_paise, cancel_hours, combo_paise)
            if not state["lead"].get("course_code") and context.get("course"):
                state["course"] = context["course"]
            return _resume(state, courses, side["reply"])
        if step == "cb_course" and low in {"same", "that one", "yes"} and state.get("course"):
            text = courses[state["course"]]["label"]
        reply, next_state, suggestions = _handle_callback_flow(text, state, leads_path, on_save_lead=on_save_lead, courses=courses)
        course = next_state["lead"].get("course_code") or state.get("course")
        if course:
            next_state["course"] = course
        if next_state["flow"] == "cb_course" and course:
            return _resume(next_state, courses, reply if step == "cb_course" else "")
        return _answer(next_state, reply, suggestions)

    if "trial" in low and re.search(r"\b(free|credits?|cost|fee|what|how much)\b", low):
        return _answer(state, "A trial is free and uses no practice credits. Request a callback and the office will confirm a time, instructor and vehicle.", ["Request a callback", "Compare all courses"])
    if re.search(r"\b(callback|call back|call me|enquir\w*|join|trial|sign up)\b", low):
        course = _detect_course_code(text, courses) or state.get("course")
        next_state = {"flow": "cb_name", "lead": {}, "course": course}
        detail = f" for {courses[course]['label']}" if course else ""
        return _resume(next_state, courses, f"I can take a callback request{detail}. The office confirms trials and bookings separately.")
    return _faq(text, state, courses, extra_paise, cancel_hours, combo_paise)


PROMPTS = {
    "cb_name": ("What fictional name should I use?", ["Aarav Kulkarni"]),
    "cb_phone": ("What’s your 10-digit demo phone number starting with 000?", ["0000000817"]),
    "cb_course": ("Which course would you like?", [c["label"] for c in COURSES.values()]),
    "cb_time": ("Would you prefer morning, afternoon, or evening lessons?", ["Morning", "Afternoon", "Evening"]),
    "cb_ll": ("Do you have a valid learner’s licence?", ["Yes, I have an LL", "No, need Form 2"]),
}


def _answer(state, reply, suggestions):
    return {"reply": reply, "state": state, "suggestions": suggestions, "blocked": False}


def _resume(state, courses, prefix=""):
    prompt, choices = PROMPTS[state["flow"]]
    if state["flow"] == "cb_course":
        choices = [c["label"] for c in courses.values()]
    if state["flow"] == "cb_course" and state.get("course"):
        label = courses[state["course"]]["label"]
        prompt = f"Should I use {label} for the callback? You can also choose another course."
        choices = [label] + [c for c in choices if c != label]
    return _answer(state, (prefix + "\n\n" + prompt).strip(), choices + ["Cancel"])


def _faq(text, state, courses, extra_paise, cancel_hours, combo_paise):
    low = text.casefold().strip(" .!?")
    explicit = _detect_course_code(low, courses)
    code = explicit or state.get("course")
    topic = state.get("topic")
    previous = state.get("course")
    asks_test_car = re.search(r"\b(?:test (?:car|vehicle|day)|familiar (?:car|vehicle)|car for (?:the |my )?test|rto test)\b", low)
    if asks_test_car:
        explicit = "plus"
    if explicit:
        state["course"] = explicit

    def say(reply, suggestions, subject=None):
        state["topic"] = subject
        return _answer(state, reply, suggestions)

    def asks(pattern):
        return re.search(r"\b(?:" + pattern + r")\b", low)

    choices = [c["label"] for c in courses.values()]
    rates = {c["label"]: c.get("extra_lesson_paise", extra_paise)
             for key, c in courses.items() if key != "refresh"}
    if len(set(rates.values())) == 1:
        extra_text = f"Extra practice costs {_rupees_text(next(iter(rates.values())))} per lesson outside the Refresher course."
    else:
        extra_text = "Extra lessons: " + ", ".join(
            f"{label} {_rupees_text(amount)}" for label, amount in rates.items()
        ) + "."
    if asks(r"combo|bundle|both courses|combination"):
        options = []
        for key in ("car", "plus"):
            total = courses["two"]["price_paise"] + courses[key]["price_paise"] - combo_paise
            options.append(f"{courses['two']['label']} + {courses[key]['label']}: {_rupees_text(total)}")
        note = f"Combo discount: {_rupees_text(combo_paise)}." if combo_paise else "No combo discount is active."
        return say("\n".join([note, *options]), choices)

    callback = "Request a callback"
    compare = "Compare all courses"
    follow = ["How long is each lesson?", "Is pickup included?", "Extra lesson cost", callback]

    if low in {"help", "menu", "main menu", "topics"}:
        return say("Choose a topic or type your question.", QUICK_REPLIES_HOME)
    if low in {"more questions", "faq", "faqs", "other questions", "q&a"}:
        return say("What else would you like help with?", [
            "Book a lesson", "Is a trial free?", "Home pickup", "Payments", "Test car",
            "Mock test", "Form 2 & learner's licence", "My progress", "Documents",
            "Parent access", "Main menu",
        ])
    if asks(r"parent|family|share progress"):
        return say("Open Learn → Parent access and create a link. Anyone with it can view scores and recommendations for seven days. Revoke it there to stop sharing early.",
                   ["My progress", "Road signs quiz", "Main menu"])
    if asks(r"progress|readiness|ratings?|scores?|attendance"):
        return say("Open Progress for completed lessons, instructor ratings and your last five signs quizzes. The combined score gives equal weight to practical skills and your latest quiz. Find attendance under Learn → Attendance.",
                   ["Road signs quiz", "Parent access", "How do credits work?"])
    if asks(r"documents?|upload|proof|photo|signature"):
        return say("Open Learn → Documents to upload fictional identity or address proof as JPEG, PNG or PDF up to 2 MB. Photos must be JPEG or PNG. Sign your enrolment there. Keep documents out of chat.",
                   ["Form 2 & learner's licence", "My progress", "Main menu"])
    if asks(r"transfer|transferable|return(?:ed)? credits?|credit refund"):
        return say(f"Cancelling at least {cancel_hours} hours ahead returns the credit to your own balance for another lesson. Credits cannot be sent to someone else. A returned credit does not trigger a cash refund.",
                   ["Cancellation policy", "How many credits do I get?", "Book a lesson"], "credits")
    if asks(r"remaining|balance|left") and (asks("credits?|lessons?") or topic == "credits"):
        return say("Open Progress to see your balance. Available credits can be booked now. Reserved credits cover upcoming lessons. Used credits include completed lessons and late cancellations. I can’t access your personal balance here.",
                   ["How many credits do I get?", "Extra lesson cost", "Cancellation policy"], "credits")
    if asks(r"unavailable|substitute|fallback|on leave|fully booked") or (
            topic == "instructor" and asks(r"not available|not free|busy|absent|another one")):
        return say("We check the rest of your selected day first. If your preferred instructor has no suitable time, you’ll see other qualified instructors. Confirm a substitute or try a different day. Your saved preference stays the same.",
                   ["Change my instructor", "Book a lesson", "Test car"], "instructor")
    if asks(r"clear|remove|reset|change") and (topic == "instructor" or asks(r"instructor|coach|preference")):
        return say("Open My record → Preferred instructor. Choose another name, or select Any available instructor to clear the preference. Select Save preference. Existing bookings keep their assigned instructor.",
                   ["What if they’re unavailable?", "Reschedule a lesson", "Main menu"], "instructor")
    if asks(r"compare|all courses|vs|versus|difference between"):
        codes = list(courses)
        if "all" not in low:
            parts = re.split(r"\s+(?:vs\.?|versus|and|with|to)\s+", low)
            named = list(dict.fromkeys(filter(None, (_detect_course_code(part, courses) for part in parts))))
            if len(named) == 1 and previous and named[0] != previous:
                named.insert(0, previous)
            if len(named) >= 2:
                codes = named
        state.pop("course", None)
        lines = [_course_summary(k, courses) for k in codes]
        lines.append(extra_text)
        if combo_paise:
            lines.append(f"Save {_rupees_text(combo_paise)} when combining Two-Wheeler with either full car course.")
        return say("\n".join(lines), [courses[k]["label"] for k in codes] + [callback])

    if asks(r"mock test|study guide|road signs?|quiz|practice test"):
        return say("Take the free six-question mock test on the homepage. Enrolled learners can open Learn → Test prep for the full guide. The separate signs quiz saves your scores under Progress.",
                   ["Learner’s licence", "How do credits work?", callback])
    if asks_test_car:
        return say("Car + Licence includes a school car for test day. Open My record → Reserve familiar test car. Choose a car you’ve practised in and a school instructor. Review any substitutes before confirming. This uses no practice credit. Confirm the RTO appointment separately.",
                   ["Car + Licence", "Choose an instructor", callback])
    if asks(r"woman|female|lady"):
        return say("You can request a woman instructor during registration. The office confirms availability. You can also choose a named instructor in My record.",
                   ["Choose an instructor", "Home pickup", callback], "instructor")
    if asks(r"instructors?|coach|trainer|teacher"):
        return say("Under My record, choose a preferred instructor and save. We check that instructor first on your chosen date. If unavailable, you can confirm a substitute or change dates. A substitute won’t replace your saved preference.",
                   ["What if they’re unavailable?", "Change my instructor", "Woman instructor option?", "Test car"], "instructor")
    if (asks(r"credits?") and asks(r"how many|number of|per student")) or (
            topic == "credits" and (low == "how many" or explicit and not asks("price|cost|pickup|extra|cancel|book"))):
        state["topic"] = "credits"
        return _credits(code, state, courses)
    if asks(r"reschedul\w*|cancel\w*|breakdown|late|move (?:a |my )?lesson"):
        hours = f"School hours are {SCHOOL_HOURS} daily.\n" if asks(r"timings?|hours?") else ""
        return say(hours + f"Open My schedule → Upcoming → Manage lesson. Rescheduling keeps the same credit.\nCancel at least {cancel_hours} hours before the start to get it back. Later cancellations use one credit. Within that window, contact the office to move a lesson. For school disruptions, the credit stays reserved for a replacement.",
                   ["How many credits do I get?", "Can I transfer credits?", "Book a lesson"], "credits")
    if asks(r"credits?") and not asks("extra|additional"):
        if explicit:
            state["topic"] = "credits"
            return _credits(code, state, courses)
        return say("One credit covers one practical lesson.\n• Available — ready to book.\n• Reserved — held for an upcoming lesson.\n• Used — a completed lesson or late cancellation.\nFor example, with 20 credits, 11 used and 3 reserved, you can book 6 more lessons.",
                   ["How many credits do I get?", "Credits left", "Cancellation policy", "Can I transfer credits?", "Extra lesson cost"], "credits")

    if asks(r"form 2|ll|sarathi|expiry|validity|learner['’]?s? licen[cs]e"):
        return say("If your learner’s licence is pending, select No during registration to download blank Form 2. FirstGear shows reminders for 30 days after issue and six calendar months after issue. Check My record for your dates.",
                   ["Mock test", "Test car", callback])
    if asks(r"timings?|opening|hours?|open|close|shifts?|weekends?|sunday|saturday"):
        return say(f"FirstGear Pune is open daily from {SCHOOL_HOURS}. Choose a date and earliest start time under My schedule to see available lessons.",
                   ["Book a lesson", "Cancellation policy", callback])
    if asks(r"payments?|pay|upi|cash|card|instalments?|installments?|refund"):
        return say("The office records cash, card and UPI payments, including partial payments. Open My record to check your balance. Contact the office for refunds.",
                   ["How much?", "How do credits work?", callback])
    if asks(r"book\w*|slots?|whatsapp|availability|available"):
        return say("Enrolled learners can open My schedule → Find a lesson, choose a date and confirm an available time. I can’t see live slots, book here or send WhatsApp messages.",
                   ["Choose an instructor", "How do credits work?", callback])
    if asks(r"which course includes|rto|licence package|license package|paperwork"):
        code = state["course"] = "plus"
        return say(_course_summary(code, courses) + "\nCar Learner covers the same practical lessons without the licence package.", follow)
    subject = None
    for key, pattern in (
        ("extra", r"extra|additional|more lessons?|\d+ more"),
        ("pickup", r"pick[ -]?up|area"),
        ("length", r"minutes?|duration|how long|how many(?: practical)? (?:classes|lessons|sessions)|lesson length|class length"),
        ("price", r"prices?|fees?|costs?|how much|charges?|rate"),
        ("includes", r"included?|includes|inclusions|theory|simulator"),
    ):
        if asks(pattern):
            subject = key
            break
    if not subject and explicit and (not previous or low.startswith(("what about", "and ", "how about"))):
        subject = topic
    if not code and subject == "pickup":
        return say("Home pickup is included with Car Learner and Car + Licence. Enter your pickup area during registration.", choices, subject)
    if not code and subject == "extra":
        return say(f"{extra_text} Refresher lessons cost {_rupees_text(courses['refresh']['price_paise'])} each. Which course should I calculate the total for?", choices, subject)
    if not code and (subject == "price" or asks("courses|packages")):
        return _faq("Compare all courses", state, courses, extra_paise, cancel_hours, combo_paise)
    if not code and subject:
        return say("Which course do you mean?", choices, subject)
    if code and (explicit or subject or low in {"that one", "this one", "more", "tell me more"}):
        c = courses[code]
        label = c["label"]
        price = c["price_paise"]
        quantity = re.search(r"(?<![\d.])([1-9]\d?)\s+(?:extra|additional|more|refresher|lessons?)\b", low)
        if subject == "extra" or (quantity and code == "refresh"):
            unit = price if code == "refresh" else courses[code].get("extra_lesson_paise", extra_paise)
            reply = f"{label} · {_rupees_text(unit)} per " + ("lesson." if code == "refresh" else "extra lesson.")
            if quantity:
                count = int(quantity[1])
                total = count * unit + (0 if code == "refresh" else price)
                unit_label = "lesson" if code == "refresh" else "extra lesson"
                reply += f"\nEstimated total for {label} with {count} {unit_label}{'s' if count != 1 else ''} is {_rupees_text(total)}."
        elif subject == "pickup":
            reply = (f"{label} includes home pickup. Enter your pickup area during registration."
                     if code in ("car", "plus") else f"Home pickup isn’t listed for {label}. Ask the office about your area.")
        elif subject == "length":
            reply = (f"Each {label} lesson lasts {c['minutes']} minutes." if c["included"] == 1 else
                     f"{label} includes {c['included']} practical lessons of {c['minutes']} minutes each.")
        elif subject == "price":
            reply = f"{label} costs {_rupees_text(price)}" + (" per lesson." if code == "refresh" else ".")
        else:
            reply = _course_summary(code, courses)
        return say(reply, follow, subject)
    if asks("hi|hello|hey|namaste"):
        return say("Welcome to FirstGear Pune. Which course are you interested in?", QUICK_REPLIES_HOME)
    return say(FALLBACK_REPLY, QUICK_REPLIES_HOME)


def _credits(code, state, courses):
    if not code:
        lines = [f"• {c['label']} — {c['included']} credit{'s' if c['included'] != 1 else ''}" for c in courses.values()]
        return _answer(state, "Starting credits depend on the course.\n" + "\n".join(lines),
                       [c["label"] for c in courses.values()])
    c = courses[code]
    return _answer(state, f"{c['label']} includes {c['included']} practice credit{'s' if c['included'] != 1 else ''}. Each covers one lesson. Check My progress for your remaining balance.", ["Extra lesson cost", "Cancellation policy"])
