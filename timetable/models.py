from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


class Lesson(models.Model):
    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        NEEDS_RESCHEDULE = "needs_reschedule", "Needs rescheduling"
        COMPLETED = "completed", "Completed"
        LATE_CANCELLED = "late_cancelled", "Late cancelled"
        CANCELLED = "cancelled", "Cancelled"

    learner = models.ForeignKey(
        "core.Learner", on_delete=models.PROTECT, related_name="lessons"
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

    def __str__(self):
        return f"{self.learner} · {self.start:%Y-%m-%d %H:%M}"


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
