"""Smart Gemini + Python hybrid routing, live aggregate context, and structured lead extraction."""

from __future__ import annotations

import json
import re
from typing import Any

from django.core.cache import cache

from ai_calling import receptionist
from ai_calling.school_knowledge import build_knowledge_text
from core.templatetags.core_money import rupees
from .pricing import get_courses, get_fee_settings
from chatbox.assistant import FALLBACK_REPLY, QUICK_REPLIES_HOME
from core.courses import COURSE_REQUIREMENTS, COURSES, CURRICULUM

VALID_TIMES = ("Morning", "Afternoon", "Evening")
VALID_REASONS = ("enquiry", "renewal")

_EXACT_MENU_CHIPS = frozenset(
    {
        "hi",
        "hello",
        "hey",
        "namaste",
        "help",
        "menu",
        "main menu",
        "topics",
        "more questions",
        "faq",
        "faqs",
        "other questions",
        "q&a",
        "compare all courses",
        "how do credits work?",
        "choose an instructor",
        "timings & cancellation rule",
        "request a callback",
        "form 2 & learner's licence",
        "which course includes a licence?",
        "book a lesson",
        "is a trial free?",
        "home pickup",
        "payments",
        "test car",
        "mock test",
        "my progress",
        "documents",
        "parent access",
    }
)

# Signals that a user wants nuanced reasoning, advice, comparison, correction, or non-English reply.
_NUANCE_RE = re.compile(
    r"\b("
    r"scared|nervous|afraid|anxious|beginner|first time|never driven|confidence|calm|"
    r"recommend|suggest|should i|which one|better|best|worth|difference|compare|versus|vs|"
    r"work|office|college|student|job|shift|until|after \d|before \d|weekend|busy|"
    r"wife|husband|sister|brother|daughter|son|mother|father|mom|dad|friend|senior|elder|"
    r"traffic|slope|hill|highway|parking|clutch|gear|rain|weather|monsoon|"
    r"install?ments?|emi|gst|tax|lesson card|readiness|certificate|"
    r"actually|instead|change my|switch to|not sure|confused|help me|"
    r"kya|kitna|chahiye|kaise|kab|kahan|batao|bata|sikhna|seekhna|bhai|namaskar|ahe|kay"
    r")\b",
    re.I,
)


def live_school_snapshot() -> str:
    """Return non-PII aggregate school stats cached briefly for grounded Gemini replies."""
    cached = cache.get("fg_ai_school_snapshot")
    if cached:
        return cached
    try:
        from timetable.models import InstructorProfile, VehicleProfile

        cars = VehicleProfile.objects.filter(active=True, vehicle__kind="car").count()
        scooters = VehicleProfile.objects.filter(active=True, vehicle__kind="scooter").count()
        coaches = InstructorProfile.objects.filter(active=True).count()
        women = InstructorProfile.objects.filter(active=True, woman_instructor=True).count()
        parts = [
            f"Live fleet summary (counts only): {cars} active dual-control cars, {scooters} active scooters, {coaches} active instructors ({women} woman instructor{'s' if women != 1 else ''}).",
        ]
    except Exception:
        parts = []

    curriculum_lines = []
    for code, items in CURRICULUM.items():
        reqs = COURSE_REQUIREMENTS.get(code, {})
        label = COURSES.get(code, {}).get("label", code)
        skills = ", ".join(name for _, name in items[:6])
        curriculum_lines.append(
            f"- {label}: {reqs.get('theory', 0)} theory, {reqs.get('signs', 0)} signs, {reqs.get('simulator', 0)} simulator; key skills include {skills}."
        )
    parts.append("Curriculum & readiness summary:\n" + "\n".join(curriculum_lines))
    text = "\n".join(parts)
    cache.set("fg_ai_school_snapshot", text, timeout=60)
    return text


def voice_faq():
    """Keep the local voice fallback in sync without changing standalone demo defaults."""
    courses = get_courses()
    fees = get_fee_settings()
    faq = dict(receptionist.FAQ)
    offers = []
    for code, item in courses.items():
        label, count, price = item["label"], item["included"], rupees(item["price_paise"])
        offers.append(f"{label} ({price}{' per lesson' if code == 'refresh' else ''})")
        faq[code] = (
            f"{label} costs {price[1:]} rupees for {count} lesson{'s' if count != 1 else ''} "
            f"of {item['minutes']} minutes each. {item['inclusions']}"
        )
    faq["courses"] = "We offer " + ", ".join(offers) + ". Which one interests you?"
    extra_vals = {item["extra_lesson_paise"] for code, item in courses.items() if code != "refresh"}
    if len(extra_vals) == 1:
        extra_text = f"An extra practical lesson costs {rupees(next(iter(extra_vals)))[1:]} rupees"
    else:
        parts = ", ".join(
            f"{item['label']}: {rupees(item['extra_lesson_paise'])[1:]} rupees"
            for code, item in courses.items() if code != "refresh"
        )
        extra_text = f"Extra practical lesson fees vary by course ({parts})"
    faq["extra"] = (
        f"{extra_text}, "
        f"except for the Refresher course at {rupees(courses['refresh']['price_paise'])[1:]} rupees per lesson."
    )
    if fees.get("combo_discount_paise", 0) > 0:
        faq["courses"] += (
            f" Learners combining Two-Wheeler with a car course get "
            f"{rupees(fees['combo_discount_paise'])[1:]} rupees off the additional course."
        )
    faq["cancel"] = (
        f"Cancel at least {fees['free_cancel_hours']} hours before your lesson for free. "
        "Late cancellations use a credit, but school breakdowns never do."
    )
    return faq


def _live_pricing_text():
    fees = get_fee_settings()
    lines = ["Current live fee structure & credits:"]
    for code, item in get_courses().items():
        extra_note = (
            ""
            if code == "refresh"
            else f" Extra lesson: {rupees(item['extra_lesson_paise'])}."
        )
        lines.append(
            f"- {item['label']} (code: {code}): {rupees(item['price_paise'])}, "
            f"{item['included']} lesson(s) × {item['minutes']} min.{extra_note} {item['inclusions']}"
        )
    combo_note = (
        f"Combo discount (Two-Wheeler + 4-Wheeler): {rupees(fees['combo_discount_paise'])} off the added course. "
        if fees.get("combo_discount_paise", 0) > 0
        else ""
    )
    lines.append(
        f"Default extra practical lesson (non-refresher): {rupees(fees['extra_lesson_paise'])}. "
        f"{combo_note}"
        f"Cancel at least {fees['free_cancel_hours']} hours before the lesson for free. "
        "Late cancellations use a credit. School disruptions never cost a credit."
    )
    return "\n".join(lines)


def build_system_prompt(*, mode: str = "call") -> str:
    style = (
        "Mode: Live voice call. Keep 'reply' ultra-natural, warm, spoken English/Hinglish/Hindi/Marathi, 1–3 concise sentences without bullet points or markdown."
        if mode == "call"
        else "Mode: Website chatbox. Keep 'reply' clear, helpful, friendly, 2–4 concise sentences (short line breaks allowed if comparing options)."
    )
    return (
        receptionist.BASE_PROMPT
        + "\n" + build_knowledge_text(include_pricing=False)
        + "\n" + _live_pricing_text()
        + "\n\n"
        + live_school_snapshot()
        + "\n\n"
        + style
        + """

Respond ONLY with valid JSON (no markdown fences) matching this schema:
{
  "reply": "string — your answer to the user",
  "extracted_lead": {
    "name": "string or null",
    "phone": "10-digit string (digits only) or null",
    "course_code": "two | car | plus | refresh | null",
    "preferred_time": "Morning | Afternoon | Evening | null",
    "has_ll": "true | false | null",
    "wants_trial": "true | false | null",
    "callback_reason": "enquiry | renewal | null"
  },
  "suggestions": ["up to 3 short follow-up chip labels"],
  "ready_to_save": false
}
Only populate extracted_lead fields explicitly stated or corrected by the user. Set ready_to_save=true only when name, 10-digit phone, course_code, preferred_time, and has_ll are all known from the conversation."""
    )


def should_use_gemini(
    message: str,
    *,
    python_reply: str | None = None,
    mode: str = "chat",
    has_history: bool = False,
) -> bool:
    clean = (message or "").strip()
    if not clean:
        return False
    low = clean.casefold().strip(" .!?")
    if low in _EXACT_MENU_CHIPS:
        return False
    if python_reply == FALLBACK_REPLY or python_reply == "":
        return True
    # Never let a callback slot-filling prompt swallow a user question.
    is_callback_prompt = bool(
        python_reply
        and any(
            marker in python_reply
            for marker in (
                "fictional name should I use",
                "ten-digit demo phone",
                "Do you prefer morning, afternoon, or evening",
                "Do you have a learner's licence?",
            )
        )
    )
    if is_callback_prompt and (
        "?" in clean
        or re.match(r"^(?:uh+|um+|hmm+|well)[,\s]+(?:can|could|what|how|is|are|do|does)\b", low)
    ):
        return True
    if _NUANCE_RE.search(clean):
        return True
    # Multi-clause or longer conversational questions benefit from Gemini reasoning.
    words = clean.split()
    if len(words) >= 9 or clean.count("?") >= 2:
        return True
    if " and " in low and len(words) >= 6:
        return True
    if mode == "call" and has_history and len(words) >= 7:
        return True
    return False


def _clean_lead_fields(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    name = raw.get("name")
    if isinstance(name, str) and 2 <= len(name.strip()) <= 100 and not receptionist.sensitive(name):
        out["name"] = name.strip()
    phone = raw.get("phone")
    if isinstance(phone, str):
        digits = re.sub(r"\D", "", phone)
        if digits.startswith("91") and len(digits) == 12:
            digits = digits[2:]
        if re.fullmatch(r"000[0-9]{7}", digits):
            out["phone"] = digits
    code = raw.get("course_code")
    if isinstance(code, str) and code in COURSES:
        out["course_code"] = code
    shift = raw.get("preferred_time")
    if isinstance(shift, str) and shift.title() in VALID_TIMES:
        out["preferred_time"] = shift.title()
    for key in ("has_ll", "wants_trial"):
        val = raw.get(key)
        if isinstance(val, bool):
            out[key] = val
    reason = raw.get("callback_reason")
    if isinstance(reason, str) and reason in VALID_REASONS:
        out["callback_reason"] = reason
    return out


def parse_gemini_response(raw_text: str) -> dict[str, Any]:
    """Parse structured JSON from Gemini, gracefully accepting plain text replies (and mocks)."""
    text = (raw_text or "").strip()
    if not text:
        return {"reply": "", "extracted_lead": {}, "suggestions": [], "ready_to_save": False}

    # Strip accidental ```json ... ``` markdown fences if a model adds them.
    candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.S).strip()
    if candidate.startswith("{"):
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict) and isinstance(obj.get("reply"), str):
            reply = obj["reply"].strip()[:600]
            suggestions = [
                str(s).strip()[:40]
                for s in (obj.get("suggestions") or [])
                if isinstance(s, str) and str(s).strip()
            ][:4]
            return {
                "reply": reply,
                "extracted_lead": _clean_lead_fields(obj.get("extracted_lead")),
                "suggestions": suggestions,
                "ready_to_save": bool(obj.get("ready_to_save")),
            }

    return {
        "reply": text[:600],
        "extracted_lead": {},
        "suggestions": [],
        "ready_to_save": False,
    }


def merge_lead_fields(base: dict[str, Any], extracted: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base or {})
    merged.update(_clean_lead_fields(extracted))
    return merged


def default_suggestions(reply_text: str) -> list[str]:
    low = (reply_text or "").lower()
    if "installment" in low or "₹" in low:
        return ["Compare all courses", "Request a callback", "Timings & cancellation rule"]
    return list(QUICK_REPLIES_HOME[:4])
