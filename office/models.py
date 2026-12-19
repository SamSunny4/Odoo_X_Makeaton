from django.conf import settings
from django.db import models
from django.db.models import Q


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


class Charge(models.Model):
    class Kind(models.TextChoices):
        INITIAL = "initial", "Initial course fee"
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
                fields=["learner"],
                condition=Q(kind="initial"),
                name="office_one_initial_charge_per_learner",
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

    learner = models.ForeignKey(
        "core.Learner",
        on_delete=models.PROTECT,
        related_name="payments",
    )
    amount_paise = models.PositiveIntegerField()
    mode = models.CharField(max_length=8, choices=Mode)
    paid_on = models.DateField()
    request_key = models.CharField(max_length=64, unique=True)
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
