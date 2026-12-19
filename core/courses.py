COURSES = {
    "two": {
        "label": "Two-Wheeler",
        "kind": "scooter",
        "minutes": 30,
        "included": 10,
        "price_paise": 350000,
        "inclusions": "Road signs class.",
    },
    "car": {
        "label": "Car Learner",
        "kind": "car",
        "minutes": 45,
        "included": 20,
        "price_paise": 750000,
        "inclusions": "Home pickup, theory and 4 simulator sessions.",
    },
    "plus": {
        "label": "Car + Licence",
        "kind": "car",
        "minutes": 45,
        "included": 20,
        "price_paise": 1050000,
        "inclusions": (
            "Home pickup, theory, 4 simulator sessions, forms, RTO test booking "
            "and a school car on test day."
        ),
    },
    "refresh": {
        "label": "Refresher",
        "kind": "car",
        "minutes": 60,
        "included": 1,
        "price_paise": 70000,
        "inclusions": "For licence holders. Pay per lesson.",
    },
}

CAR_CURRICULUM = (
    ("cockpit_drill", "Cockpit drill"),
    ("clutch_control", "Clutch control"),
    ("gear_changes", "Gear changes"),
    ("steering_control", "Steering control"),
    ("left_turns", "Left turns"),
    ("right_turns", "Right turns"),
    ("traffic_signals", "Traffic signals"),
    ("reverse_parking", "Reverse parking"),
    ("hill_start", "Hill start"),
    ("mock_test_route", "Mock test route"),
)

CURRICULUM = {
    "two": (
        ("controls_balance", "Controls & balance"),
        ("braking_stops", "Braking & stops"),
        ("lane_signals", "Signals & lane discipline"),
        ("turns", "Left & right turns"),
        ("figure_eight", "Slow-speed figure-8"),
        ("traffic_signs", "Traffic signs & road sense"),
    ),
    "car": CAR_CURRICULUM,
    "plus": CAR_CURRICULUM,
    "refresh": (
        ("traffic_confidence", "Traffic confidence"),
        ("parking_reversing", "Parking & reversing"),
        ("highway_merge", "Highway / merge awareness"),
        ("hazard_scanning", "Hazard scanning"),
    ),
}

COURSE_REQUIREMENTS = {
    "two": {"theory": 0, "signs": 1, "simulator": 0},
    "car": {"theory": 1, "signs": 1, "simulator": 4},
    "plus": {"theory": 1, "signs": 1, "simulator": 4},
    "refresh": {"theory": 0, "signs": 0, "simulator": 0},
}
