import calendar
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.utils import timezone

from core.courses import COURSES
from core.models import Learner
from core.roles import role_of

from .models import Charge, LicenceRecord, Payment

EXTRA_LESSON_PAISE = 45000
REFRESHER_LESSON_PAISE = COURSES["refresh"]["price_paise"]
EXPIRY_WARNING_DAYS = 14


def add_calendar_months(start_date, months):
    month_index = start_date.month - 1 + months
    year = start_date.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return start_date.replace(year=year, month=month, day=min(start_date.day, last_day))


def add_six_calendar_months(issue_date):
    return add_calendar_months(issue_date, 6)


def licence_status(record, today=None):
    today = today or timezone.localdate()
    if record is None or record.ll_issue_date is None:
        return {
            "pending": True,
            "earliest_test_date": None,
            "expiry_date": None,
            "days_until_expiry": None,
            "warnings": [],
            "has_alert": False,
        }

    issue = record.ll_issue_date
    earliest = issue + timedelta(days=30)
    expiry = add_six_calendar_months(issue)
    days_until_expiry = (expiry - today).days
    warnings = []

    if record.test_date is not None:
        if record.test_date < earliest:
            warnings.append(
                {
                    "code": "early_test",
                    "message": (
                        "Early test warning: test date is less than 30 days after "
                        "the learner's licence issue date."
                    ),
                }
            )
        if record.test_date > expiry:
            warnings.append(
                {
                    "code": "test_after_expiry",
                    "message": (
                        "Test date is after the 6-month learner's licence expiry date."
                    ),
                }
            )

    if days_until_expiry < 0:
        warnings.append(
            {
                "code": "expired",
                "message": (
                    "Learner's licence appears expired (brief-based reminder; "
                    "not RTO approval)."
                ),
            }
        )
    elif days_until_expiry <= EXPIRY_WARNING_DAYS:
        warnings.append(
            {
                "code": "expiring_soon",
                "message": (
                    f"Learner's licence expires in {days_until_expiry} "
                    f"day{'s' if days_until_expiry != 1 else ''} "
                    "(brief-based reminder; not RTO approval)."
                ),
            }
        )

    return {
        "pending": False,
        "earliest_test_date": earliest,
        "expiry_date": expiry,
        "days_until_expiry": days_until_expiry,
        "warnings": warnings,
        "has_alert": bool(warnings),
    }


def count_expiry_alerts(today=None):
    today = today or timezone.localdate()
    threshold = today + timedelta(days=EXPIRY_WARNING_DAYS)
    count = 0
    for issue_date in LicenceRecord.objects.filter(
        ll_issue_date__isnull=False
    ).values_list("ll_issue_date", flat=True):
        if add_six_calendar_months(issue_date) <= threshold:
            count += 1
    return count


def ledger_totals(learner):
    # Aggregate charges and payments separately so joins cannot multiply totals.
    charged = (
        Charge.objects.filter(learner=learner).aggregate(total=Sum("amount_paise"))[
            "total"
        ]
        or 0
    )
    collected = (
        Payment.objects.filter(learner=learner).aggregate(total=Sum("amount_paise"))[
            "total"
        ]
        or 0
    )
    return {
        "charged_paise": charged,
        "collected_paise": collected,
        "outstanding_paise": charged - collected,
    }


def summary(user):
    role = role_of(user)
    if role == "learner":
        learner = Learner.objects.filter(user=user).first()
        if learner is None:
            return {"balance_paise": None, "expiry_alerts": None}
        totals = ledger_totals(learner)
        return {"balance_paise": totals["outstanding_paise"], "expiry_alerts": None}
    if role == "admin":
        return {"balance_paise": None, "expiry_alerts": count_expiry_alerts()}
    return {"balance_paise": None, "expiry_alerts": None}


def update_intake(
    learner_id,
    *,
    has_ll,
    preferred_time,
    pickup,
    instructor_preference,
    course_code=None,
):
    with transaction.atomic():
        learner = Learner.objects.get(pk=learner_id)
        update_fields = ["has_ll", "preferred_time", "pickup", "instructor_preference"]
        if course_code and course_code != learner.course_code:
            if learner.stage == Learner.Stage.ENROLLED:
                raise ValidationError("Course and stage cannot change after enrolment.")
            if course_code not in COURSES:
                raise ValidationError("Selected course is not available.")
            learner.course_code = course_code
            update_fields.append("course_code")

        learner.has_ll = has_ll
        learner.preferred_time = preferred_time
        learner.pickup = pickup
        learner.instructor_preference = instructor_preference
        learner.save(update_fields=update_fields)
        return learner


def mark_trial(learner_id):
    with transaction.atomic():
        learner = Learner.objects.get(pk=learner_id)
        if learner.stage == Learner.Stage.ENROLLED:
            raise ValidationError("Course and stage cannot change after enrolment.")
        if learner.stage == Learner.Stage.TRIAL:
            return learner, False
        learner.stage = Learner.Stage.TRIAL
        learner.save(update_fields=["stage"])
        return learner, True


def enrol_learner(learner_id, request_key=None, charged_on=None, actor=None):
    with transaction.atomic():
        learner = Learner.objects.get(pk=learner_id)
        if learner.course_code not in COURSES:
            raise ValidationError("Selected course is not available.")

        if learner.stage == Learner.Stage.ENROLLED:
            existing = Charge.objects.filter(
                learner=learner, kind=Charge.Kind.INITIAL
            ).first()
            if existing is None:
                course = COURSES[learner.course_code]
                key = request_key or f"initial-learner-{learner.pk}"
                existing = Charge.objects.create(
                    learner=learner,
                    kind=Charge.Kind.INITIAL,
                    course_code=learner.course_code,
                    label=f"{course['label']} course fee",
                    amount_paise=course["price_paise"],
                    charged_on=charged_on or timezone.localdate(),
                    request_key=key,
                    created_by=actor,
                )
            return learner, existing, False

        key = request_key or f"initial-learner-{learner.pk}"
        conflict = Charge.objects.filter(request_key=key).first()
        if conflict is not None and conflict.learner_id != learner.pk:
            raise ValidationError("Invalid form submission key. Please reload and try again.")

        course = COURSES[learner.course_code]
        learner.stage = Learner.Stage.ENROLLED
        learner.save(update_fields=["stage"])

        try:
            with transaction.atomic():
                charge = Charge.objects.create(
                    learner=learner,
                    kind=Charge.Kind.INITIAL,
                    course_code=learner.course_code,
                    label=f"{course['label']} course fee",
                    amount_paise=course["price_paise"],
                    charged_on=charged_on or timezone.localdate(),
                    request_key=key,
                    created_by=actor,
                )
        except IntegrityError:
            charge = Charge.objects.get(learner=learner, kind=Charge.Kind.INITIAL)
            return learner, charge, False

        return learner, charge, True


def record_payment(learner_id, amount_paise, mode, paid_on, request_key, actor=None):
    if mode not in {choice for choice, _ in Payment.Mode.choices}:
        raise ValidationError("Select a valid payment mode.")
    if not isinstance(amount_paise, int) or amount_paise <= 0:
        raise ValidationError("Amount must be greater than zero.")

    with transaction.atomic():
        learner = Learner.objects.get(pk=learner_id)
        if learner.stage != Learner.Stage.ENROLLED:
            raise ValidationError("Payments can only be recorded for enrolled learners.")

        existing = Payment.objects.filter(request_key=request_key).first()
        if existing is not None:
            if existing.learner_id != learner.pk:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        totals = ledger_totals(learner)
        if totals["outstanding_paise"] <= 0:
            raise ValidationError("No balance is due for this learner.")
        if amount_paise > totals["outstanding_paise"]:
            raise ValidationError("Payment exceeds the outstanding balance.")

        try:
            with transaction.atomic():
                payment = Payment.objects.create(
                    learner=learner,
                    amount_paise=amount_paise,
                    mode=mode,
                    paid_on=paid_on,
                    request_key=request_key,
                    recorded_by=actor,
                )
        except IntegrityError:
            existing = Payment.objects.get(request_key=request_key)
            if existing.learner_id != learner.pk:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        return payment, True


def add_extra_charge(learner_id, kind, charged_on, request_key, actor=None):
    specs = {
        Charge.Kind.EXTRA: ("Extra practical lesson", EXTRA_LESSON_PAISE, None),
        Charge.Kind.REFRESHER: (
            "Additional refresher lesson",
            REFRESHER_LESSON_PAISE,
            "refresh",
        ),
    }
    if kind not in specs:
        raise ValidationError("Select a valid add-on charge.")

    label, amount_paise, fixed_course_code = specs[kind]

    with transaction.atomic():
        learner = Learner.objects.get(pk=learner_id)
        if learner.stage != Learner.Stage.ENROLLED:
            raise ValidationError("Extra lessons can only be added for enrolled learners.")
        if kind == Charge.Kind.EXTRA and learner.course_code == "refresh":
            raise ValidationError(
                "Use an additional refresher lesson (₹700) for refresher learners."
            )
        if kind == Charge.Kind.REFRESHER and learner.course_code != "refresh":
            raise ValidationError(
                "Additional refresher lessons (₹700) apply only to refresher learners."
            )

        existing = Charge.objects.filter(request_key=request_key).first()
        if existing is not None:
            if existing.learner_id != learner.pk or existing.kind != kind:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        try:
            with transaction.atomic():
                charge = Charge.objects.create(
                    learner=learner,
                    kind=kind,
                    course_code=fixed_course_code or learner.course_code,
                    label=label,
                    amount_paise=amount_paise,
                    charged_on=charged_on,
                    request_key=request_key,
                    created_by=actor,
                )
                Learner.objects.filter(pk=learner.pk).update(
                    added_credits=F("added_credits") + 1
                )
        except IntegrityError:
            existing = Charge.objects.get(request_key=request_key)
            if existing.learner_id != learner.pk or existing.kind != kind:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        return charge, True


def collections_overview():
    # Compute sums independently per learner so multiple charges/payments never multiply.
    charge_by_learner = dict(
        Charge.objects.values("learner_id")
        .annotate(total=Sum("amount_paise"))
        .values_list("learner_id", "total")
    )
    payment_by_learner = dict(
        Payment.objects.values("learner_id")
        .annotate(total=Sum("amount_paise"))
        .values_list("learner_id", "total")
    )

    course_totals = {
        code: {
            "code": code,
            "label": course["label"],
            "enrolled_count": 0,
            "charged_paise": 0,
            "collected_paise": 0,
            "outstanding_paise": 0,
        }
        for code, course in COURSES.items()
    }
    unpaid_learners = []

    learners = Learner.objects.filter(stage=Learner.Stage.ENROLLED).order_by("name", "pk")
    for learner in learners:
        charged = charge_by_learner.get(learner.pk, 0)
        collected = payment_by_learner.get(learner.pk, 0)
        outstanding = charged - collected
        bucket = course_totals.get(learner.course_code)
        if bucket is not None:
            bucket["enrolled_count"] += 1
            bucket["charged_paise"] += charged
            bucket["collected_paise"] += collected
            bucket["outstanding_paise"] += outstanding
        if outstanding > 0:
            unpaid_learners.append(
                {
                    "learner": learner,
                    "course_label": COURSES.get(learner.course_code, {}).get(
                        "label", learner.course_code
                    ),
                    "charged_paise": charged,
                    "collected_paise": collected,
                    "outstanding_paise": outstanding,
                }
            )

    rows = list(course_totals.values())
    totals = {
        "charged_paise": sum(r["charged_paise"] for r in rows),
        "collected_paise": sum(r["collected_paise"] for r in rows),
        "outstanding_paise": sum(r["outstanding_paise"] for r in rows),
    }
    return {
        "course_rows": rows,
        "unpaid_learners": unpaid_learners,
        "totals": totals,
    }
