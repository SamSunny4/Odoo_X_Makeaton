from django.conf import settings
from django.db import models

from .courses import COURSES


class AccountAccess(models.Model):
    """Office-issued access for instructors and walk-in students."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="access")
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    issued = models.DateTimeField(null=True)
    expires = models.DateTimeField(null=True)
    digest = models.CharField(max_length=64, blank=True)
    verified_at = models.DateTimeField(null=True)
    verified_phone = models.CharField(max_length=10, blank=True)
    last_error = models.CharField(max_length=200, blank=True, default="")
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )


class Learner(models.Model):
    class Source(models.TextChoices):
        WEB = "web", "Web"
        CALL = "call", "Call"
        WALK_IN = "walk_in", "Walk-in"
        WHATSAPP = "whatsapp", "WhatsApp"

    class Stage(models.TextChoices):
        ENQUIRY = "enquiry", "Enquiry"
        TRIAL = "trial", "Trial requested"
        ENROLLED = "enrolled", "Enrolled"

    class Exit(models.TextChoices):
        COMPLETED = "completed", "Course completed"
        WITHDRAWN = "withdrawn", "Withdrawn"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    # Keep the original intake stage for historical enrolment and payment reports.
    course_exit = models.CharField(max_length=12, choices=Exit, blank=True, default="")
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=20)
    source = models.CharField(max_length=12, choices=Source, default=Source.WEB)
    stage = models.CharField(max_length=12, choices=Stage, default=Stage.ENQUIRY)
    course_code = models.CharField(
        max_length=12, choices=[(code, course["label"]) for code, course in COURSES.items()]
    )
    has_ll = models.BooleanField(default=False)
    preferred_time = models.CharField(max_length=80, blank=True, default="")
    pickup_minutes = models.PositiveSmallIntegerField(default=0)
    pickup = models.CharField(max_length=200, blank=True, default="")
    instructor_preference = models.CharField(max_length=100, blank=True, default="")
    preferred_instructor = models.ForeignKey(
        "Instructor", null=True, blank=True, on_delete=models.SET_NULL, related_name="preferred_by"
    )
    added_credits = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def get_course_code_display(self):
        from office.pricing import get_course

        course = get_course(self.course_code)
        return course["label"] if course else self.course_code

    def __str__(self):
        return self.name


class CourseEnrolment(models.Model):
    """Additional or primary course enrolment under a single learner/user account."""

    learner = models.ForeignKey(
        Learner, on_delete=models.CASCADE, related_name="enrolments"
    )
    course_code = models.CharField(
        max_length=12,
        choices=[(code, course["label"]) for code, course in COURSES.items()],
    )
    is_primary = models.BooleanField(default=False)
    added_credits = models.PositiveIntegerField(default=0)
    course_exit = models.CharField(
        max_length=12, choices=Learner.Exit, blank=True, default=""
    )
    price_charged_paise = models.PositiveIntegerField(default=0)
    discount_paise = models.PositiveIntegerField(default=0)
    upgraded_from_code = models.CharField(max_length=12, blank=True, default="")
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_primary", "enrolled_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["learner", "course_code"],
                name="core_unique_learner_course_enrolment",
            ),
        ]

    def get_course_code_display(self):
        from office.pricing import get_course

        course = get_course(self.course_code)
        return course["label"] if course else self.course_code

    def __str__(self):
        return f"{self.learner.name} · {self.get_course_code_display()}"


class Instructor(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    code = models.CharField(max_length=12, unique=True)
    name = models.CharField(max_length=100)
    shift_start = models.TimeField()
    shift_end = models.TimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(shift_end__gt=models.F("shift_start")),
                name="core_instructor_positive_shift",
            ),
        ]

    def __str__(self):
        return f"{self.code} · {self.name}"


class Vehicle(models.Model):
    class Kind(models.TextChoices):
        CAR = "car", "Car"
        SCOOTER = "scooter", "Scooter"

    code = models.CharField(max_length=12, unique=True)
    kind = models.CharField(max_length=8, choices=Kind)

    def __str__(self):
        return self.code
