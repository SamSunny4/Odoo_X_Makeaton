from django.conf import settings
from django.db import models
from django.db.models import Q


class PhoneChallenge(models.Model):
    phone_digest = models.CharField(max_length=64, db_index=True)
    ip_digest = models.CharField(max_length=64, db_index=True)
    created = models.DateTimeField(auto_now_add=True, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)


class SchoolRegistration(models.Model):
    STATES = [
        ("AP", "Andhra Pradesh"), ("KA", "Karnataka"), ("KL", "Kerala"),
        ("MH", "Maharashtra"), ("PY", "Puducherry"), ("TN", "Tamil Nadu"),
        ("TS", "Telangana"),
    ]
    learner = models.OneToOneField("core.Learner", on_delete=models.CASCADE, related_name="registration")
    state = models.CharField(max_length=2, choices=STATES)
    request_key = models.UUIDField(unique=True)


class LicenceRecord(models.Model):
    class TestResult(models.TextChoices):
        PENDING = "pending", "Pending"
        PASS = "pass", "Pass"
        FAIL = "fail", "Fail"
        ABSENT = "absent", "Absent"

    learner = models.OneToOneField(
        "core.Learner",
        on_delete=models.CASCADE,
        related_name="licence_record",
    )
    id_seen = models.BooleanField(default=False)
    address_proof_seen = models.BooleanField(default=False)
    photo_seen = models.BooleanField(default=False)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    checked_at = models.DateTimeField(null=True, blank=True)
    ll_issue_date = models.DateField(null=True, blank=True)
    test_date = models.DateField(null=True, blank=True)
    test_result = models.CharField(
        max_length=12,
        choices=TestResult,
        default=TestResult.PENDING,
    )

    def __str__(self):
        return f"Licence checklist · {self.learner_id}"


class TestAttempt(models.Model):
    learner = models.ForeignKey("core.Learner", on_delete=models.CASCADE, related_name="test_attempts")
    test_date = models.DateField()
    result = models.CharField(max_length=12, choices=LicenceRecord.TestResult.choices)

    class Meta:
        ordering = ["test_date"]
        constraints = [
            models.UniqueConstraint(fields=["learner", "test_date"], name="one_attempt_per_test_date"),
        ]


class Charge(models.Model):
    class Kind(models.TextChoices):
        SCHOOL = "school", "Licence service"
        GOV = "gov", "Government fee"
        INITIAL = "initial", "Initial course fee"
        UPGRADE = "upgrade", "Course upgrade"
        EXTRA = "extra", "Extra lesson"
        REFRESHER = "refresher", "Refresher lesson"

    learner = models.ForeignKey(
        "core.Learner",
        on_delete=models.PROTECT,
        related_name="charges",
    )
    kind = models.CharField(max_length=12, choices=Kind)
    course_code = models.CharField(max_length=12, blank=True, default="")
    label = models.CharField(max_length=100)
    amount_paise = models.PositiveIntegerField()
    charged_on = models.DateField()
    request_key = models.CharField(max_length=64, unique=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    void_reason = models.CharField(max_length=200, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["charged_on", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["learner", "course_code"],
                condition=Q(kind="initial"),
                name="office_one_initial_charge_per_learner_course",
            ),
            models.CheckConstraint(
                condition=Q(amount_paise__gt=0),
                name="office_charge_positive_amount",
            ),
        ]

    def __str__(self):
        return f"{self.label} ({self.amount_paise}p)"


class Payment(models.Model):
    class Mode(models.TextChoices):
        CASH = "cash", "Cash"
        CARD = "card", "Card"
        UPI = "upi", "UPI"

    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        DEMO = "demo", "Demo (simulated)"
        REVERSED = "reversed", "Reversed"

    learner = models.ForeignKey(
        "core.Learner",
        on_delete=models.PROTECT,
        related_name="payments",
    )
    amount_paise = models.PositiveIntegerField()
    mode = models.CharField(max_length=8, choices=Mode)
    status = models.CharField(
        max_length=12, choices=Status, default=Status.CONFIRMED, db_index=True
    )
    paid_on = models.DateField()
    request_key = models.CharField(max_length=64, unique=True)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    reversal_reason = models.CharField(max_length=200, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["paid_on", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_paise__gt=0),
                name="office_payment_positive_amount",
            ),
        ]

    def __str__(self):
        return f"{self.get_mode_display()} ({self.amount_paise}p)"


class Callback(models.Model):
    class Reason(models.TextChoices):
        ENQUIRY = "enquiry", "Enquiry follow-up"
        RENEWAL = "renewal", "Licence renewal follow-up"

    class Outcome(models.TextChoices):
        PENDING = "pending", "Pending"
        REACHED = "reached", "Reached"
        RETRY = "retry", "Retry"
        DECLINED = "declined", "Declined"

    ACTIVE_OUTCOMES = (Outcome.PENDING, Outcome.RETRY)

    learner = models.ForeignKey(
        "core.Learner",
        on_delete=models.CASCADE,
        related_name="callbacks",
    )
    reason = models.CharField(max_length=12, choices=Reason)
    due_date = models.DateField()
    outcome = models.CharField(
        max_length=12,
        choices=Outcome,
        default=Outcome.PENDING,
    )
    note = models.CharField(max_length=200, blank=True, default="")
    request_key = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_date", "pk"]

    def __str__(self):
        return f"{self.get_reason_display()} ({self.due_date})"


class Installment(models.Model):
    learner = models.ForeignKey(
        "core.Learner", on_delete=models.CASCADE, related_name="installments"
    )
    course_code = models.CharField(max_length=12, blank=True, default="")
    label = models.CharField(max_length=80)
    amount_paise = models.PositiveIntegerField()
    due_date = models.DateField(db_index=True)
    before_lesson = models.PositiveSmallIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date", "before_lesson", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_paise__gt=0),
                name="office_installment_positive_amount",
            ),
        ]

    def __str__(self):
        return f"{self.label} ({self.amount_paise}p due {self.due_date})"


class CourseSetting(models.Model):
    """Admin-configurable overrides for default course fees and lesson credits."""

    code = models.CharField(max_length=12, primary_key=True)
    label = models.CharField(max_length=60)
    included_credits = models.PositiveSmallIntegerField()
    minutes = models.PositiveSmallIntegerField()
    price_paise = models.PositiveIntegerField()
    extra_lesson_paise = models.PositiveIntegerField(null=True, blank=True)
    inclusions = models.CharField(max_length=300, blank=True, default="")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(included_credits__gte=1),
                name="office_course_setting_positive_credits",
            ),
            models.CheckConstraint(
                condition=Q(minutes__gte=15),
                name="office_course_setting_min_minutes",
            ),
            models.CheckConstraint(
                condition=Q(price_paise__gt=0),
                name="office_course_setting_positive_price",
            ),
            models.CheckConstraint(
                condition=Q(extra_lesson_paise__isnull=True) | Q(extra_lesson_paise__gt=0),
                name="office_course_setting_positive_extra",
            ),
        ]

    def __str__(self):
        return f"{self.label} ({self.included_credits} credits, {self.price_paise}p)"


class SchoolFeeSetting(models.Model):
    """Singleton row (pk=1) for school-wide add-on fees and cancellation rules."""

    extra_lesson_paise = models.PositiveIntegerField(default=45000)
    combo_discount_paise = models.PositiveIntegerField(default=0)
    free_cancel_hours = models.PositiveSmallIntegerField(default=3)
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
                condition=Q(extra_lesson_paise__gt=0),
                name="office_fee_setting_positive_extra",
            ),
            models.CheckConstraint(
                condition=Q(free_cancel_hours__lte=48),
                name="office_fee_setting_cancel_hours_cap",
            ),
        ]

    def __str__(self):
        return f"Extra lesson {self.extra_lesson_paise}p, free cancel {self.free_cancel_hours}h"
