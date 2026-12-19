"""FirstGear Pune knowledge base synced with core/courses.py and timetable/services.py."""

SCHOOL_INFO = {
    "name": "FirstGear Driving School",
    "city": "Pune",
    "open_time": "06:00",
    "close_time": "20:00",
    "free_cancel_hours": 3,
    "extra_lesson_rupees": 450,
    "ll_min_days_before_test": 30,
    "ll_validity_months": 6,
    "demo_phone_rule": "Use fictional 10-digit numbers starting with 000 for demos.",
}

COURSES = {
    "two": {
        "label": "Two-Wheeler",
        "vehicle": "Scooter",
        "minutes": 30,
        "included_lessons": 10,
        "price_rupees": 3500,
        "inclusions": "Road signs class.",
    },
    "car": {
        "label": "Car Learner",
        "vehicle": "Car (dual-control)",
        "minutes": 45,
        "included_lessons": 20,
        "price_rupees": 7500,
        "inclusions": "Home pickup, theory and 4 simulator sessions.",
    },
    "plus": {
        "label": "Car + Licence",
        "vehicle": "Car (dual-control)",
        "minutes": 45,
        "included_lessons": 20,
        "price_rupees": 10500,
        "inclusions": (
            "Home pickup, theory, 4 simulator sessions, forms, RTO test booking "
            "and a school car on test day."
        ),
    },
    "refresh": {
        "label": "Refresher",
        "vehicle": "Car (dual-control)",
        "minutes": 60,
        "included_lessons": 1,
        "price_rupees": 700,
        "inclusions": "For licence holders. Pay per lesson.",
    },
}

LEAD_SCHEMA_HINT = {
    "name": "Caller's fictional name or empty string",
    "phone": "10-digit phone starting with 000 for demo, or empty string",
    "course_code": "one of: two, car, plus, refresh, or empty string",
    "preferred_time": "Morning, Afternoon, or empty string",
    "has_ll": "true, false, or null",
    "wants_trial": "true or false",
    "callback_reason": "enquiry or renewal",
    "notes": "Short 1-sentence summary for the office team",
}


def build_knowledge_text() -> str:
    lines = [
        f"School: {SCHOOL_INFO['name']} ({SCHOOL_INFO['city']})",
        f"Timings: {SCHOOL_INFO['open_time']} to {SCHOOL_INFO['close_time']} daily.",
        f"Cancellation rule: Free if cancelled at least {SCHOOL_INFO['free_cancel_hours']} hours before start; late cancellations count as a used lesson. School disruptions (like breakdowns) never cost a lesson.",
        f"Extra practical lesson fee (non-refresher): ₹{SCHOOL_INFO['extra_lesson_rupees']} per lesson.",
        f"Learner's licence reminders: test eligibility begins {SCHOOL_INFO['ll_min_days_before_test']} days after issue; validity is {SCHOOL_INFO['ll_validity_months']} calendar months (brief-based reminder, not RTO approval).",
        "",
        "Courses:",
    ]
    for code, info in COURSES.items():
        lines.append(
            f"- {info['label']} (code: {code}): ₹{info['price_rupees']:,}, "
            f"{info['included_lessons']} lesson(s) × {info['minutes']} min, "
            f"{info['vehicle']}. Includes: {info['inclusions']}"
        )
    return "\n".join(lines)
