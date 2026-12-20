"""Offline routing and reviewed, fictional callback records."""
import csv
import json
import re
import os
from datetime import datetime, timezone
from pathlib import Path

try:
    from .school_knowledge import COURSES, build_knowledge_text
except ImportError:
    from school_knowledge import COURSES, build_knowledge_text

BASE_PROMPT = Path(__file__).with_name("prompt.txt").read_text(encoding="utf8")
PROMPT = BASE_PROMPT + "\n" + build_knowledge_text()
PRICES = {key: f"{c['label']} costs {c['price_rupees']:,} rupees for {c['included_lessons']} " +
          ("lesson" if c["included_lessons"] == 1 else "lessons") +
          f" of {c['minutes']} minutes each. {c['inclusions']}" for key, c in COURSES.items()}
FAQ = {
    "hours": "We're open daily from 6 AM to 8 PM in Pune.",
    "cancel": "Cancel at least three hours before your lesson for free. Late cancellations use a credit, but school breakdowns never do.",
    "pickup": "Home pickup is included with Car Learner and Car plus Licence. The office will confirm your pickup point.",
    "extra": "An extra practical lesson costs 450 rupees, except for the Refresher course at 700 rupees per lesson.",
    "courses": "We offer Two-Wheeler (₹3,500), Car Learner (₹7,500), Car plus Licence (₹10,500) and Refresher (₹700 per lesson). Which one interests you?",
    **PRICES,
}
HANDOFF = "The office can confirm that for you. Would you like a callback?"
PRIVATE = "Please use fictional details only. For a callback, use a ten-digit demo phone starting with three zeros."


def sensitive(text):
    if re.search(r"\b(?:aadhaar|aadhar|pan card|cvv|pin code|[a-z]{5}\d{4}[a-z])\b", text, re.I):
        return True
    for number in re.findall(r"\d(?:[ -]*\d){8,}", text):
        if not re.fullmatch(r"000[0-9]{7}", re.sub(r"\D", "", number)):
            return True
    return False


def course(text):
    for code, pattern in [
        ("plus", r"car\s*(?:(?:with|and|plus|\+)\s*(?:a\s*)?licen[sc]e|plus\b)"),
        ("refresh", r"refresh|licen[sc]e holder"),
        ("two", r"two[ -]?wheel|2[ -]?wheel|scooter|bike"),
        ("car", r"\bcar\b"),
    ]:
        if re.search(pattern, text, re.I):
            return code
    return ""


def draft(history):
    fields = {}
    last_prompt = ""
    for msg in history:
        text = msg["content"]
        if msg["role"] == "assistant":
            last_prompt = text
            continue
        if sensitive(text):
            continue
        name = re.search(r"(?i:\b(?:my name is|i am|i'm|this is))\s+([A-Za-z'-]+(?:\s+[A-Z][a-z'-]+)?)", text)
        if name and name[1].lower() not in ("interested", "looking", "calling", "a", "from"):
            fields["name"] = name[1].strip()
        elif "fictional name should I use" in last_prompt and re.fullmatch(r"[A-Za-z][A-Za-z '-]{1,45}", text):
            fields["name"] = text.strip()
        phone = re.search(r"(?<!\d)0[ -]*0[ -]*0(?:[ -]*[0-9]){7}(?!\d)", text)
        if phone:
            fields["phone"] = re.sub(r"\D", "", phone[0])
        if course(text):
            fields["course_code"] = course(text)
        shift = re.search(r"\b(morning|afternoon|evening)\b", text, re.I)
        if shift:
            fields["preferred_time"] = shift[1].title()
        if re.search(r"\btrial\b", text, re.I):
            fields["wants_trial"] = not bool(re.search(r"no trial|don't want|do not want", text, re.I))
        if re.search(r"\brenewal\b", text, re.I):
            fields["callback_reason"] = "renewal"
        if text.lower().strip(" .!") in ("yes", "no") and "Do you have a learner" in last_prompt:
            fields["has_ll"] = text.lower().startswith("yes")
        if re.search(r"(learner'?s? licen[sc]e|\bLL\b)", text, re.I):
            if re.search(r"don't have|do not have|\bno\b|without", text, re.I):
                fields["has_ll"] = False
            elif re.search(r"i (?:already )?have", text, re.I):
                fields["has_ll"] = True
    return fields


def quick_reply(text, history, *, faq=FAQ):
    t = text.lower()
    if sensitive(text):
        return PRIVATE
    if re.search(r"cancel|breakdown|reschedul", t):
        return faq["cancel"]
    if re.search(r"pick[ -]?up", t):
        return faq["pickup"]
    if re.search(r"opening|open\b|hours|timings|close\b", t):
        return faq["hours"]
    if re.search(r"extra (practical )?(class|lesson)", t):
        return faq["extra"]
    if re.search(r"^(?:hi|hello|hey)[.! ]*$", t):
        return "Welcome to FirstGear in Pune. How can I help you today?"
    asks_price = bool(re.search(r"\b(?:pric(?:e|es|ing)|cost|fees?|how much|charges?|rates?|packages?)\b", t))
    asks_question = (
        "?" in text
        or bool(re.search(r"^(?:uh+|um+|hmm+|well|actually)[,\s]+(?:can|could|what|how|when|where|which|do|does|is|are|tell)\b", t))
        or bool(re.search(r"^(?:can|could|what|how|when|where|which|do|does|is|are|will|tell me)\b", t))
        or asks_price
    )
    if re.search(r"\b(?:stop|never ?mind|forget it|cancel (?:the |this )?call ?back)\b", t):
        return "No problem, I've paused the callback request. What else can I help you with?"
    if asks_price and course(t):
        return faq[course(t)]
    if asks_price:
        return faq["courses"]
    previous = " ".join(m["content"] for m in history if m["role"] == "user")
    last_bot = next((m["content"] for m in reversed(history) if m["role"] == "assistant"), "")
    in_callback_prompt = any(
        marker in last_bot
        for marker in (
            "fictional name should I use",
            "ten-digit demo phone",
            "Which one interests you?",
            "Do you prefer morning, afternoon, or evening",
            "Do you have a learner's licence?",
        )
    )
    wants_callback_now = bool(re.search(r"\b(?:call ?back|call me|trial|enro[l]+|join|book)\b", t))
    if (wants_callback_now or in_callback_prompt) and not asks_question:
        info = draft(history + [{"role": "user", "content": text}])
        for key, question in [
            ("name", "What fictional name should I use for the callback?"),
            ("phone", "What is your ten-digit demo phone number starting with three zeros? You can type it."),
            ("course_code", faq["courses"]),
            ("preferred_time", "Do you prefer morning, afternoon, or evening lessons?"),
            ("has_ll", "Do you have a learner's licence? You can select Yes or No in the form."),
        ]:
            if key not in info:
                return question
        return "Please review the callback form and save it. The office will need to confirm availability."
    if re.search(r"\b(?:lessons?|include|tell me about)\b", t) or len(t.split()) <= 4:
        code = course(t) or (course(previous) if asks_price else "")
        if code:
            return faq[code]
        if re.search(r"\bcourses?\b", t):
            return faq["courses"]
    return ""


def validate(fields):
    if not isinstance(fields, dict) or not isinstance(fields.get("name"), str):
        raise ValueError("Enter a fictional name.")
    name = fields["name"].strip()
    phone = fields.get("phone")
    if not re.fullmatch(r"[A-Za-z][A-Za-z '-]{1,99}", name):
        raise ValueError("Enter a fictional name using letters, spaces, apostrophes or hyphens.")
    if not isinstance(phone, str) or not re.fullmatch(r"000[0-9]{7}", phone):
        raise ValueError("Use exactly ten digits beginning with 000.")
    if fields.get("course_code") not in tuple(COURSES):
        raise ValueError("Select a course.")
    if fields.get("preferred_time") not in ("Morning", "Afternoon", "Evening"):
        raise ValueError("Choose a shift.")
    if fields.get("callback_reason") not in ("enquiry", "renewal"):
        raise ValueError("Choose a callback reason.")
    if any(type(fields.get(k)) is not bool for k in ("wants_trial", "has_ll")):
        raise ValueError("Confirm trial and learner's licence status.")
    return dict(name=name, phone=phone, source="call", **{
        k: fields[k] for k in ("course_code", "preferred_time", "callback_reason", "has_ll", "wants_trial")
    })


def save(fields, folder=Path(".")):
    row = validate(fields)
    path = folder / "captured_leads.json"
    rows = json.loads(path.read_text(encoding="utf8")) if path.exists() else []
    if not any(all(old.get(k) == v for k, v in row.items()) for old in rows):
        rows.append(dict(row, captured_at=datetime.now(timezone.utc).isoformat(timespec="seconds")))
    if len(rows) > 50:
        raise ValueError("Batch full. Download the files and start a new runtime.")
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(rows, indent=2), encoding="utf8")
    os.replace(temp, path)
    with path.with_suffix(".csv").open("w", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, fieldnames=[*row, "captured_at"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)
