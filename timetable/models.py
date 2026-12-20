from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


class Lesson(models.Model):
    class Purpose(models.TextChoices):
        PRACTICE = "practice", "Practical"
        TRIAL = "trial", "Trial"
        TEST = "test", "RTO test"

    purpose = models.CharField(max_length=12, choices=Purpose.choices, default=Purpose.PRACTICE)

    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        NEEDS_RESCHEDULE = "needs_reschedule", "Needs rescheduling"
        COMPLETED = "completed", "Completed"
        NO_SHOW = "no_show", "Learner absent"
        LATE_CANCELLED = "late_cancelled", "Late cancelled"
        CANCELLED = "cancelled", "Cancelled"

    learner = models.ForeignKey(
        "core.Learner", on_delete=models.PROTECT, related_name="lessons"
    )
    enrolment = models.ForeignKey(
        "core.CourseEnrolment",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="lessons",
    )
    instructor = models.ForeignKey(
        "core.Instructor", on_delete=models.PROTECT, related_name="lessons"
    )
    vehicle = models.ForeignKey(
        "core.Vehicle", on_delete=models.PROTECT, related_name="lessons"
    )
    start = models.DateTimeField()
    end = models.DateTimeField()
    status = models.CharField(
        max_length=20, choices=Status, default=Status.BOOKED, db_index=True
    )
    change_pending = models.BooleanField(default=False)
    recovery_due = models.DateTimeField(null=True, blank=True, db_index=True)
    proposed_start = models.DateTimeField(null=True, blank=True)
    proposed_end = models.DateTimeField(null=True, blank=True)
    proposed_instructor = models.ForeignKey(
        "core.Instructor", null=True, blank=True, on_delete=models.PROTECT, related_name="proposed_lessons"
    )
    proposed_vehicle = models.ForeignKey(
        "core.Vehicle", null=True, blank=True, on_delete=models.PROTECT, related_name="proposed_lessons"
    )
    outcome_review_needed = models.BooleanField(default=False, db_index=True)
    outcome_review_reason = models.CharField(max_length=200, blank=True, default="")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    instructor_rate_paise = models.PositiveIntegerField(null=True, blank=True)
    disruption_reason = models.CharField(max_length=200, blank=True, default="")
    skill = models.CharField(max_length=100, blank=True, default="")
    rating = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    note = models.CharField(max_length=400, blank=True, default="")
    completed_at = models.DateTimeField(null=True, blank=True)
    seed_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end__gt=F("start")),
                name="timetable_lesson_positive_window",
            ),
            models.CheckConstraint(
                condition=Q(rating__isnull=True) | Q(rating__gte=1, rating__lte=5),
                name="timetable_lesson_rating_range",
            ),
        ]
        indexes = [
            models.Index(fields=["start", "end"], name="timetable_l_start_end"),
            models.Index(
                fields=["learner", "start"], name="timetable_l_learner_start"
            ),
            models.Index(
                fields=["instructor", "start"], name="timetable_l_instr_start"
            ),
            models.Index(fields=["vehicle", "start"], name="timetable_l_vehicle_start"),
            models.Index(fields=["status", "start"], name="timetable_l_status_start"),
        ]

    @property
    def effective_course_code(self):
        return self.enrolment.course_code if self.enrolment_id else self.learner.course_code

    @property
    def assigned_draft(self):
        draft = getattr(self, "training_draft", None)
        if draft and draft.instructor_id == self.instructor_id:
            return draft
        return None

    @property
    def has_proposal(self):
        return bool(self.change_pending and self.proposed_start and self.proposed_end)

    @property
    def offer_start(self):
        return self.proposed_start if self.has_proposal else self.start

    @property
    def offer_end(self):
        return self.proposed_end if self.has_proposal else self.end

    @property
    def offer_instructor(self):
        return self.proposed_instructor if self.has_proposal and self.proposed_instructor_id else self.instructor

    @property
    def offer_vehicle(self):
        return self.proposed_vehicle if self.has_proposal and self.proposed_vehicle_id else self.vehicle

    def __str__(self):
        return f"{self.learner} · {self.start:%Y-%m-%d %H:%M}"


class InstructorBlock(models.Model):
    """Short-window unavailability (e.g., instructor absent/late) with return-to-duty."""

    instructor = models.ForeignKey(
        "core.Instructor", on_delete=models.PROTECT, related_name="blocks"
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=200, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(ends_at__gt=F("starts_at")),
                name="timetable_block_valid_window",
            ),
        ]

    def __str__(self):
        return f"{self.instructor.code} unavailable from {self.starts_at:%Y-%m-%d %H:%M}"


class ContactAttempt(models.Model):
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="contact_attempts")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    at = models.DateTimeField(auto_now_add=True)
    reached = models.BooleanField(default=False)
    note = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["-at", "-pk"]


class ScheduleEvent(models.Model):
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    at = models.DateTimeField(auto_now_add=True)
    action = models.CharField(max_length=80)
    previous = models.CharField(max_length=240, blank=True)
    current = models.CharField(max_length=240)
    instructor = models.ForeignKey("core.Instructor", null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-pk"]

    def get_learner_message(self):
        # Staff-entered incident and cancellation notes stay in the office.
        if self.action in ("Offer accepted", "Replacement offered", "Waitlist offer",
                           "Lesson moved", "Late cancelled", "Offer declined", "Cancelled"):
            return self.action
        if self.action in ("Offer expired", "Recovery window expired"):
            return "Expired without charge"
        return "School schedule update"


class WaitEntry(models.Model):
    learner = models.ForeignKey("core.Learner", on_delete=models.CASCADE)
    day = models.DateField(db_index=True)
    joined = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["joined", "pk"]
        constraints = [models.UniqueConstraint(fields=["learner", "day"], name="one_wait_per_day")]


class WeatherOverride(models.Model):
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="weather_overrides")
    lesson_version = models.DateTimeField()
    conditions = models.CharField(max_length=240)
    allowed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    role = models.CharField(max_length=16)
    allowed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["lesson", "lesson_version", "conditions"],
                name="unique_lesson_weather_override",
            )
        ]


class TrainingDraft(models.Model):
    lesson = models.OneToOneField(Lesson, on_delete=models.CASCADE, related_name="training_draft")
    instructor = models.ForeignKey("core.Instructor", on_delete=models.CASCADE)
    skill = models.CharField(max_length=100, blank=True)
    note = models.CharField(max_length=400)
    updated_at = models.DateTimeField(auto_now=True)


class InstructorLeave(models.Model):
    instructor = models.ForeignKey(
        "core.Instructor", on_delete=models.PROTECT, related_name="leaves"
    )
    date = models.DateField(db_index=True)
    reason = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "instructor__code"]
        constraints = [
            models.UniqueConstraint(
                fields=["instructor", "date"],
                name="timetable_unique_instructor_leave_day",
            ),
        ]

    def __str__(self):
        return f"{self.instructor.code} leave · {self.date}"


class LeaveRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting office review"
        APPROVED = "approved", "Approved"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"
        REVERSED = "reversed", "Reversed by office"

    instructor = models.ForeignKey("core.Instructor", on_delete=models.PROTECT)
    date = models.DateField(db_index=True)
    reason = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True)
    decided_by = models.ForeignKey("auth.User", null=True, on_delete=models.SET_NULL)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["instructor", "date"], condition=models.Q(status="pending"),
                                    name="unique_pending_leave_day"),
        ]


class VehicleIssue(models.Model):
    """A report for office review, independent of the vehicle's availability."""

    lesson = models.ForeignKey(Lesson, on_delete=models.SET_NULL, null=True, related_name="vehicle_issues")
    # A later reassignment must not move this report to the replacement vehicle.
    vehicle = models.ForeignKey("core.Vehicle", on_delete=models.PROTECT, related_name="issues")
    instructor = models.ForeignKey("core.Instructor", on_delete=models.PROTECT, related_name="vehicle_issues")
    note = models.CharField(max_length=160)
    reported_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-reported_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["lesson", "vehicle", "instructor", "note"],
                condition=Q(reviewed_at__isnull=True),
                name="unique_open_vehicle_issue",
            )
        ]


class VehicleOutage(models.Model):
    vehicle = models.ForeignKey(
        "core.Vehicle", on_delete=models.PROTECT, related_name="outages"
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=200, blank=True, default="")
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="vehicle_outages",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(ends_at__gt=F("starts_at")),
                name="timetable_outage_valid_window",
            ),
        ]
        indexes = [
            models.Index(
                fields=["vehicle", "starts_at", "ends_at"],
                name="timetable_outage_window",
            ),
        ]

    def __str__(self):
        return f"{self.vehicle.code} outage from {self.starts_at:%Y-%m-%d %H:%M}"


class VehicleProfile(models.Model):
    class Transmission(models.TextChoices):
        MANUAL = "manual", "Manual"
        AUTOMATIC = "automatic", "Automatic"
        GEARLESS = "gearless", "Gearless (scooter)"

    class FuelType(models.TextChoices):
        PETROL = "petrol", "Petrol"
        CNG = "cng", "CNG"
        DIESEL = "diesel", "Diesel"
        ELECTRIC = "electric", "Electric"

    vehicle = models.OneToOneField(
        "core.Vehicle", on_delete=models.CASCADE, related_name="profile"
    )
    make_model = models.CharField(max_length=80, blank=True, default="")
    transmission = models.CharField(
        max_length=12, choices=Transmission, default=Transmission.MANUAL
    )
    fuel_type = models.CharField(
        max_length=10, choices=FuelType, default=FuelType.PETROL
    )
    model_year = models.PositiveSmallIntegerField(null=True, blank=True)
    colour = models.CharField(max_length=30, blank=True, default="")
    active = models.BooleanField(default=True)

    # CMVR Rule 24 checks (checkbox-only; no RC number or document scans)
    dual_control_fitted = models.BooleanField(default=False)
    l_plate_displayed = models.BooleanField(default=False)
    branding_displayed = models.BooleanField(default=False)
    rc_verified = models.BooleanField(default=False)

    # Statutory validity dates (no policy numbers or uploads)
    insurance_provider = models.CharField(max_length=80, blank=True, default="")
    insurance_valid_until = models.DateField(null=True, blank=True)
    puc_valid_until = models.DateField(null=True, blank=True)
    fitness_valid_until = models.DateField(null=True, blank=True)
    road_tax_valid_until = models.DateField(null=True, blank=True)

    # Mileage, fuel efficiency & periodic maintenance
    odometer_km = models.PositiveIntegerField(default=0)
    last_service_km = models.PositiveIntegerField(default=0)
    service_interval_km = models.PositiveIntegerField(default=5000)
    next_service_due = models.DateField(null=True, blank=True)
    avg_kmpl = models.DecimalField(
        max_digits=5, decimal_places=1, null=True, blank=True
    )
    daily_cost_paise = models.PositiveIntegerField(default=0)

    notes = models.CharField(max_length=200, blank=True, default="")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(service_interval_km__gt=0),
                name="timetable_vehicle_positive_service_interval",
            ),
        ]

    def __str__(self):
        return f"Profile · {self.vehicle.code}"


class ServiceLog(models.Model):
    class Kind(models.TextChoices):
        PERIODIC = "periodic", "Periodic service"
        BRAKE_CLUTCH = "brake_clutch", "Brake / clutch check"
        TYRES = "tyres", "Tyres & alignment"
        ELECTRICAL = "electrical", "Battery / electrical"
        FITNESS_PREP = "fitness_prep", "RTO fitness prep"
        REPAIR = "repair", "General repair"

    vehicle = models.ForeignKey(
        "core.Vehicle", on_delete=models.CASCADE, related_name="service_logs"
    )
    service_date = models.DateField()
    odometer_km = models.PositiveIntegerField()
    kind = models.CharField(max_length=16, choices=Kind, default=Kind.PERIODIC)
    cost_paise = models.PositiveIntegerField(default=0)
    summary = models.CharField(max_length=200)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-service_date", "-pk"]

    def __str__(self):
        return f"{self.vehicle.code} · {self.get_kind_display()} ({self.service_date})"


class InstructorProfile(models.Model):
    instructor = models.OneToOneField(
        "core.Instructor", on_delete=models.CASCADE, related_name="profile"
    )
    phone = models.CharField(max_length=20, blank=True, default="")
    woman_instructor = models.BooleanField(default=False)
    hourly_paise = models.PositiveIntegerField(default=0)
    teaches_car = models.BooleanField(default=True)
    teaches_scooter = models.BooleanField(default=False)
    languages = models.CharField(max_length=80, blank=True, default="English, Marathi, Hindi")
    active = models.BooleanField(default=True)

    # CMVR Rule 24 / 27 qualification & licence checks (no DL/badge/ID numbers)
    experience_years = models.PositiveSmallIntegerField(default=0)
    qualification_10th_seen = models.BooleanField(default=False)
    mechanic_cert_seen = models.BooleanField(default=False)
    instructor_licence_seen = models.BooleanField(default=False)
    instructor_licence_valid_until = models.DateField(null=True, blank=True)
    traffic_rules_assessed = models.BooleanField(default=False)

    notes = models.CharField(max_length=200, blank=True, default="")
    onboarding_error = models.CharField(max_length=200, blank=True, default="")
    onboarding_attempt_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["phone"],
                condition=~Q(phone=""),
                name="timetable_unique_instructor_phone",
            ),
        ]

    def __str__(self):
        return f"Profile · {self.instructor.code}"


VEHICLE_CHECK_FIELDS = (
    ("chk_mirrors_seat", "Mirrors & seat adjusted"),
    ("chk_l_plate_docs", "L-plate & documents on board"),
    ("chk_brakes_handbrake", "Brakes & handbrake working"),
    ("chk_lights_indicators", "Lights, horn & indicators OK"),
    ("chk_tyres_fuel", "Tyres & fuel level OK"),
    ("chk_dual_controls", "Dual controls / controls responsive"),
)

MANEUVER_CHECK_FIELDS = (
    ("chk_start_moveoff", "Smooth start & move-off"),
    ("chk_lane_signals", "Signals, mirrors & lane discipline"),
    ("chk_parking_reverse", "Parking / reversing maneuver"),
    ("chk_emergency_stop", "Controlled braking / stop"),
)

ALL_CHECK_FIELDS = VEHICLE_CHECK_FIELDS + MANEUVER_CHECK_FIELDS


class TestChecklist(models.Model):
    lesson = models.OneToOneField(
        Lesson, on_delete=models.CASCADE, related_name="test_checklist"
    )
    instructor = models.ForeignKey(
        "core.Instructor", on_delete=models.PROTECT, related_name="test_checklists"
    )
    vehicle = models.ForeignKey(
        "core.Vehicle", on_delete=models.PROTECT, related_name="test_checklists"
    )

    # Vehicle & safety checkboxes
    chk_mirrors_seat = models.BooleanField("Mirrors & seat adjusted", default=False)
    chk_l_plate_docs = models.BooleanField("L-plate & documents on board", default=False)
    chk_brakes_handbrake = models.BooleanField("Brakes & handbrake working", default=False)
    chk_lights_indicators = models.BooleanField("Lights, horn & indicators OK", default=False)
    chk_tyres_fuel = models.BooleanField("Tyres & fuel level OK", default=False)
    chk_dual_controls = models.BooleanField("Dual controls / controls responsive", default=False)

    # Driving test maneuver checkboxes
    chk_start_moveoff = models.BooleanField("Smooth start & move-off", default=False)
    chk_lane_signals = models.BooleanField("Signals, mirrors & lane discipline", default=False)
    chk_parking_reverse = models.BooleanField("Parking / reversing maneuver", default=False)
    chk_emergency_stop = models.BooleanField("Controlled braking / stop", default=False)

    notes = models.CharField(max_length=400, blank=True, default="")

    # Post-test odometer & issue report
    odometer_before_km = models.PositiveIntegerField(null=True, blank=True)
    odometer_after_km = models.PositiveIntegerField(null=True, blank=True)
    has_issue = models.BooleanField(default=False)
    issue_note = models.CharField(max_length=200, blank=True, default="")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    outage = models.ForeignKey(
        VehicleOutage,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="test_checklists",
    )
    is_demo = models.BooleanField(default=False)

    notes_saved_at = models.DateTimeField(null=True, blank=True)
    post_test_submitted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-pk"]

    @property
    def checked_count(self):
        return sum(1 for field, _label in ALL_CHECK_FIELDS if getattr(self, field))

    @property
    def total_checks(self):
        return len(ALL_CHECK_FIELDS)

    @property
    def distance_km(self):
        if self.odometer_before_km is None or self.odometer_after_km is None:
            return None
        return max(0, self.odometer_after_km - self.odometer_before_km)

    def __str__(self):
        return f"Test checklist · {self.lesson}"
