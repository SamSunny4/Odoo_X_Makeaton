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
    "preferred_time": "Morning, Afternoon, Evening, or empty string",
    "has_ll": "true, false, or null",
    "wants_trial": "true or false",
    "callback_reason": "enquiry or renewal",
    "notes": "Short 1-sentence summary for the office team",
}


def build_knowledge_text(*, include_pricing=True) -> str:
    lines = [
        f"School: {SCHOOL_INFO['name']} ({SCHOOL_INFO['city']})",
        f"Timings: {SCHOOL_INFO['open_time']} to {SCHOOL_INFO['close_time']} daily (Morning 06:00–12:00, Afternoon 12:00–16:00, Evening 16:00–20:00).",
        "Payment & installments: Cash, card, and UPI recorded by office. Enrolment auto-creates a 50/50 installment plan for Two-Wheeler (balance before Lesson 5) and Car/Car+Licence (balance before Lesson 10); Refresher is 100% per lesson. Printable bills offer an optional inclusive GST breakup (5%/12%/18%) separating taxable school services from exempt government RTO fees.",
        "Progress & Digital Lesson Card: Every enrolled learner gets a printable Digital Lesson Card tracking CMVR curriculum milestones (Not started, Practising, Confident, Test-ready), theory, road signs quiz, and simulator progress, plus an advisory RTO test readiness check.",
        "Instructor preference & safety: Learners can pick a preferred instructor or request a woman instructor; dual-control cars with safety pedals are used. City weather holds are checked via Open-Meteo for thunderstorms, heavy rain/gusts, or low visibility.",
        "Trial & online tools: Free trial requests use no paid credit (office confirms time/vehicle). Free 6-question Maharashtra mock test and 18-sign road signs guide are available on the website. Parent share links last 7 days.",
        f"Learner's licence reminders: test eligibility begins {SCHOOL_INFO['ll_min_days_before_test']} days after issue; validity is {SCHOOL_INFO['ll_validity_months']} calendar months (brief-based reminder, not RTO approval).",
    ]
    if not include_pricing:
        return "\n".join(lines)
    lines.extend([
        f"Cancellation rule: Free if cancelled at least {SCHOOL_INFO['free_cancel_hours']} hours before start; late cancellations count as a used lesson. School disruptions (breakdowns, instructor leave, weather holds) never cost a lesson.",
        f"Extra practical lesson fee (non-refresher): ₹{SCHOOL_INFO['extra_lesson_rupees']} per lesson. Refresher is ₹700 per 60-min lesson.",
        "", "Courses:",
    ])
    for code, info in COURSES.items():
        lines.append(
            f"- {info['label']} (code: {code}): ₹{info['price_rupees']:,}, "
            f"{info['included_lessons']} lesson(s) × {info['minutes']} min, "
            f"{info['vehicle']}. Includes: {info['inclusions']}"
        )
    return "\n".join(lines)
