from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from core.models import Instructor, Learner, Vehicle

from .models import InstructorProfile, Lesson, ServiceLog, VehicleProfile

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
                "instructor_rate_paise": 25000,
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

    _seed_profiles(today)


CAR_MODELS = (
    ("Maruti Suzuki Swift VXi", "petrol", "18.4", 32000),
    ("Hyundai Grand i10 Nios", "petrol", "17.2", 34000),
    ("Maruti Suzuki WagonR CNG", "cng", "26.5", 26000),
    ("Tata Tiago XT", "petrol", "19.0", 31000),
    ("Maruti Suzuki Alto K10", "petrol", "21.8", 24000),
    ("Hyundai i20 Sportz", "petrol", "16.5", 37000),
)
SCOOTER_MODELS = (
    ("Honda Activa 6G", "petrol", "46.0", 11000),
    ("TVS Jupiter 110", "petrol", "48.5", 10500),
    ("Suzuki Access 125", "petrol", "44.0", 12000),
    ("Hero Pleasure Plus", "petrol", "50.0", 9500),
)
INSURERS = (
    "New India Assurance",
    "HDFC ERGO",
    "ICICI Lombard",
    "Bajaj Allianz",
)


def _seed_profiles(today):
    for index, vehicle in enumerate(Vehicle.objects.order_by("kind", "code")):
        insurer = INSURERS[index % len(INSURERS)]
        if vehicle.kind == Vehicle.Kind.CAR:
            model_name, fuel, kmpl, daily_cost = CAR_MODELS[index % len(CAR_MODELS)]
            is_car07 = vehicle.code == "CAR07"
            is_car02 = vehicle.code == "CAR02"
            odometer = 24800 if is_car07 else 12000 + (index * 1100)
            last_service = 20000 if is_car07 else odometer - 1500
            defaults = {
                "make_model": model_name,
                "transmission": VehicleProfile.Transmission.MANUAL,
                "fuel_type": fuel,
                "model_year": 2022 + (index % 3),
                "colour": "White" if index % 2 == 0 else "Silver",
                "active": True,
                "dual_control_fitted": True,
                "l_plate_displayed": True,
                "branding_displayed": True,
                "rc_verified": True,
                "insurance_provider": insurer,
                "insurance_valid_until": today + timedelta(days=18 if is_car02 else 180),
                "puc_valid_until": today + timedelta(days=12 if is_car07 else 120),
                "fitness_valid_until": today + timedelta(days=260),
                "road_tax_valid_until": today + timedelta(days=365),
                "odometer_km": odometer,
                "last_service_km": last_service,
                "service_interval_km": 5000,
                "next_service_due": today + timedelta(days=10 if is_car07 else 75),
                "avg_kmpl": Decimal(kmpl),
                "daily_cost_paise": daily_cost,
            }
        else:
            model_name, fuel, kmpl, daily_cost = SCOOTER_MODELS[index % len(SCOOTER_MODELS)]
            odometer = 6200 + (index * 400)
            defaults = {
                "make_model": model_name,
                "transmission": VehicleProfile.Transmission.GEARLESS,
                "fuel_type": fuel,
                "model_year": 2023,
                "colour": "Grey" if index % 2 == 0 else "Blue",
                "active": True,
                "dual_control_fitted": False,
                "l_plate_displayed": True,
                "branding_displayed": True,
                "rc_verified": True,
                "insurance_provider": insurer,
                "insurance_valid_until": today + timedelta(days=210),
                "puc_valid_until": today + timedelta(days=140),
                "fitness_valid_until": today + timedelta(days=300),
                "road_tax_valid_until": today + timedelta(days=365),
                "odometer_km": odometer,
                "last_service_km": odometer - 800,
                "service_interval_km": 3000,
                "next_service_due": today + timedelta(days=90),
                "avg_kmpl": Decimal(kmpl),
                "daily_cost_paise": daily_cost,
            }
        VehicleProfile.objects.get_or_create(vehicle=vehicle, defaults=defaults)

    car07 = Vehicle.objects.filter(code="CAR07").first()
    if car07 is not None and not ServiceLog.objects.filter(vehicle=car07).exists():
        ServiceLog.objects.create(
            vehicle=car07,
            service_date=today - timedelta(days=60),
            odometer_km=20000,
            kind=ServiceLog.Kind.PERIODIC,
            cost_paise=325000,
            summary="Periodic oil, filter and dual-control brake check.",
        )

    for number, instructor in enumerate(Instructor.objects.order_by("code"), 1):
        exp = 4 if instructor.code == "I09" else 5 + (number % 6)
        lic_days = 20 if instructor.code == "I03" else 240 + number * 10
        InstructorProfile.objects.get_or_create(
            instructor=instructor,
            defaults={
                "phone": f"00000010{number:02}",
                "woman_instructor": number in (2, 4, 6, 8),
                "hourly_paise": 25000,
                "teaches_car": True,
                "teaches_scooter": number % 2 == 0,
                "languages": "English, Marathi, Hindi",
                "active": True,
                "experience_years": exp,
                "qualification_10th_seen": True,
                "mechanic_cert_seen": True,
                "instructor_licence_seen": True,
                "instructor_licence_valid_until": today + timedelta(days=lic_days),
                "traffic_rules_assessed": True,
            },
        )
