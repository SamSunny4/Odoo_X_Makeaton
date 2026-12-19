from datetime import datetime, time, timedelta

from django.utils import timezone

from core.models import Instructor, Learner, Vehicle

from .models import Lesson

SKILLS = [
    ("Cockpit drill", 4, "Mirrors and seat set correctly before starting."),
    ("Clutch control", 4, "Smooth starts on the flat practice ground."),
    ("Gear changes", 3, "Needs to slow down the shift from second to first."),
    ("Steering control", 4, "Steady hands through gentle bends."),
    ("Left turns", 4, "Good observation before turning."),
    ("Right turns", 3, "Check mirrors earlier before turning right."),
    ("Traffic signals", 5, "Stops smoothly and reads signals early."),
    ("Reverse parking", 3, "Reverse parking needs practice. Steering is consistent."),
    ("Hill start", 3, "Release handbrake a little later on the slope."),
    ("Narrow lane driving", 4, "Keeps a steady line past parked cars."),
    ("Mock test route", 4, "Calm on the route; watch speed near the school gate."),
]


def _at(day, clock):
    tz = timezone.get_current_timezone()
    return timezone.make_aware(datetime.combine(day, clock), tz)


def seed(today):
    learner = Learner.objects.filter(name="Demo Learner", course_code="car").first()
    instructor = Instructor.objects.filter(code="I01").first()
    vehicles = list(Vehicle.objects.filter(kind="car").order_by("code"))
    car07 = Vehicle.objects.filter(code="CAR07", kind="car").first()
    if not learner or not instructor or not car07 or len(vehicles) < 1:
        return
    start_clock = time(7, 0)

    for number in range(1, 12):
        local_day = today - timedelta(days=13 - number)
        start = _at(local_day, start_clock)
        end = start + timedelta(minutes=45)
        skill, rating, note = SKILLS[number - 1]
        Lesson.objects.get_or_create(
            seed_key=f"demo-completed-{number:02}",
            defaults={
                "learner": learner,
                "instructor": instructor,
                "vehicle": vehicles[(number - 1) % len(vehicles)],
                "start": start,
                "end": end,
                "status": Lesson.Status.COMPLETED,
                "skill": skill,
                "rating": rating,
                "note": note,
                "completed_at": end,
            },
        )

    pending_start = _at(today - timedelta(days=1), start_clock)
    Lesson.objects.get_or_create(
        seed_key="demo-pending-12",
        defaults={
            "learner": learner,
            "instructor": instructor,
            "vehicle": car07,
            "start": pending_start,
            "end": pending_start + timedelta(minutes=45),
            "status": Lesson.Status.BOOKED,
        },
    )

    future_start = _at(today + timedelta(days=1), start_clock)
    Lesson.objects.get_or_create(
        seed_key="demo-car07-tomorrow",
        defaults={
            "learner": learner,
            "instructor": instructor,
            "vehicle": car07,
            "start": future_start,
            "end": future_start + timedelta(minutes=45),
            "status": Lesson.Status.BOOKED,
        },
    )
