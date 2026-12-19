import calendar
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from core.courses import COURSES
from core.forms import student_phone
from core.models import AccountAccess, Learner
from core.roles import role_of

from .models import Callback, Charge, LicenceRecord, Payment
from .validators import MAX_AMOUNT_PAISE
from .revenue import compare, trend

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
        if record.test_date < issue:
            warnings.append(
                {
                    "code": "test_before_issue",
                    "message": (
                        "Test date is before the learner's licence issue date."
                    ),
                }
            )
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
    # Aggregate charges and confirmed payments separately so joins cannot multiply totals.
    charged = (
        Charge.objects.filter(
            learner=learner, voided_at__isnull=True, charged_on__lte=timezone.localdate()
        ).aggregate(total=Sum("amount_paise"))["total"]
        or 0
    )
    collected = (
        Payment.objects.filter(
            learner=learner,
            status=Payment.Status.CONFIRMED,
            paid_on__lte=timezone.localdate(),
        ).aggregate(total=Sum("amount_paise"))["total"]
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
    pickup_minutes=None,
    name=None,
    phone=None,
    source=None,
):
    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn. Details are locked.")
        update_fields = ["has_ll", "preferred_time", "pickup", "instructor_preference"]
        if name is not None and name.strip() and name.strip() != learner.name:
            learner.name = name.strip()
            update_fields.append("name")
        if source is not None and source in Learner.Source.values and source != learner.source:
            learner.source = source
            update_fields.append("source")
        if phone is not None and phone.strip():
            normalized = student_phone(phone) or phone.strip()
            if normalized != learner.phone:
                old_phone = learner.phone
                learner.phone = normalized
                update_fields.append("phone")
                if learner.user_id and not hasattr(learner, "registration"):
                    if student_phone(old_phone) != student_phone(normalized):
                        AccountAccess.objects.filter(user_id=learner.user_id).update(
                            digest="", expires=None, verified_phone=""
                        )
                        user = learner.user
                        user.is_active = False
                        user.set_unusable_password()
                        user.save(update_fields=["is_active", "password"])
        if pickup_minutes is not None and pickup_minutes != learner.pickup_minutes:
            if pickup_minutes > learner.pickup_minutes and learner.lessons.filter(
                status__in=["booked", "needs_reschedule"], end__gt=timezone.now()
            ).exists():
                raise ValidationError("Release upcoming bookings before increasing pickup time.")
            learner.pickup_minutes = pickup_minutes
            update_fields.append("pickup_minutes")
        if course_code and course_code != learner.course_code:
            if learner.lessons.filter(status__in=["booked", "needs_reschedule"]).exists():
                raise ValidationError("Resolve active trial bookings before changing course.")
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
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn.")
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
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn.")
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

        Callback.objects.filter(
            learner=learner,
            reason=Callback.Reason.ENQUIRY,
            outcome__in=Callback.ACTIVE_OUTCOMES,
        ).update(outcome=Callback.Outcome.REACHED, updated_by=actor, updated_at=timezone.now())
        return learner, charge, True


def record_payment(
    learner_id,
    amount_paise,
    mode,
    paid_on,
    request_key,
    actor=None,
    *,
    status=Payment.Status.CONFIRMED,
    allow_withdrawn=True,
):
    if paid_on > timezone.localdate():
        raise ValidationError("Payment date cannot be in the future.")
    if mode not in {choice for choice, _ in Payment.Mode.choices}:
        raise ValidationError("Select a valid payment mode.")
    if status not in (Payment.Status.CONFIRMED, Payment.Status.DEMO):
        raise ValidationError("Invalid payment status.")
    if (
        isinstance(amount_paise, bool)
        or not isinstance(amount_paise, int)
        or amount_paise <= 0
        or amount_paise > MAX_AMOUNT_PAISE
    ):
        raise ValidationError("Amount must be a positive integer paise value within limit.")

    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        if not allow_withdrawn and learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn. Contact the office for account settlement.")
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
                    status=status,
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


def reverse_payment(payment_id, reason, actor):
    clean = (reason or "").strip()
    if not clean:
        raise ValidationError("Enter a short reason for reversing this payment.")
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        if payment.status == Payment.Status.REVERSED:
            raise ValidationError("This payment has already been reversed.")
        if payment.status == Payment.Status.DEMO:
            raise ValidationError("Demo checkouts are simulated and do not count toward collections.")
        payment.status = Payment.Status.REVERSED
        payment.reversed_at = timezone.now()
        payment.reversed_by = actor
        payment.reversal_reason = clean[:200]
        payment.save(update_fields=["status", "reversed_at", "reversed_by", "reversal_reason"])
        return payment


def void_charge(charge_id, reason, actor):
    clean = (reason or "").strip()
    if not clean:
        raise ValidationError("Enter a short reason for voiding this charge.")
    with transaction.atomic():
        charge = Charge.objects.select_for_update().select_related("learner").get(pk=charge_id)
        if charge.voided_at is not None:
            raise ValidationError("This charge has already been voided.")
        learner = Learner.objects.select_for_update().get(pk=charge.learner_id)
        if charge.kind == Charge.Kind.INITIAL:
            if learner.lessons.filter(purpose="practice", status__in=["booked", "needs_reschedule", "completed", "late_cancelled", "no_show"]).exists():
                raise ValidationError("Cannot void the initial course fee after lessons are booked or used.")
        if charge.kind in (Charge.Kind.EXTRA, Charge.Kind.REFRESHER):
            from timetable.services import _credit_totals
            if _credit_totals(learner)["available"] <= 0:
                raise ValidationError("Cannot void this add-on charge because the credit is already reserved or used.")
            Learner.objects.filter(pk=learner.pk, added_credits__gt=0).update(
                added_credits=F("added_credits") - 1
            )
        charge.voided_at = timezone.now()
        charge.voided_by = actor
        charge.void_reason = clean[:200]
        charge.save(update_fields=["voided_at", "voided_by", "void_reason"])
        return charge


def add_extra_charge(learner_id, kind, charged_on, request_key, actor=None):
    if charged_on > timezone.localdate():
        raise ValidationError("Charge date cannot be in the future.")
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
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn.")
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
                if learner.course_exit == Learner.Exit.COMPLETED:
                    learner.course_exit = ""
                    learner.save(update_fields=["course_exit"])
        except IntegrityError:
            existing = Charge.objects.get(request_key=request_key)
            if existing.learner_id != learner.pk or existing.kind != kind:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        return charge, True


def collections_overview(today=None):
    today = today or timezone.localdate()
    # Compute sums independently per learner so multiple charges/payments never multiply.
    charge_by_learner = dict(
        Charge.objects.filter(voided_at__isnull=True, charged_on__lte=today)
        .values("learner_id")
        .annotate(total=Sum("amount_paise"))
        .values_list("learner_id", "total")
    )
    payment_by_learner = dict(
        Payment.objects.filter(status=Payment.Status.CONFIRMED, paid_on__lte=today)
        .values("learner_id")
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
    withdrawn_unpaid = []

    learners = Learner.objects.filter(stage=Learner.Stage.ENROLLED).order_by("name", "pk")
    for learner in learners:
        charged = charge_by_learner.get(learner.pk, 0)
        collected = payment_by_learner.get(learner.pk, 0)
        outstanding = charged - collected
        is_withdrawn = learner.course_exit == Learner.Exit.WITHDRAWN
        bucket = course_totals.get(learner.course_code)
        if bucket is not None:
            bucket["enrolled_count"] += 1
            bucket["charged_paise"] += charged
            bucket["collected_paise"] += collected
            if not is_withdrawn:
                bucket["outstanding_paise"] += max(0, outstanding)
        if outstanding > 0:
            row = {
                "learner": learner,
                "course_label": COURSES.get(learner.course_code, {}).get(
                    "label", learner.course_code
                ),
                "charged_paise": charged,
                "collected_paise": collected,
                "outstanding_paise": outstanding,
            }
            if is_withdrawn:
                withdrawn_unpaid.append(row)
            else:
                unpaid_learners.append(row)

    rows = list(course_totals.values())
    totals = {
        "charged_paise": sum(r["charged_paise"] for r in rows),
        "collected_paise": sum(r["collected_paise"] for r in rows),
        "outstanding_paise": sum(r["outstanding_paise"] for r in rows),
        "withdrawn_outstanding_paise": sum(r["outstanding_paise"] for r in withdrawn_unpaid),
    }
    return {
        "course_rows": rows,
        "unpaid_learners": unpaid_learners,
        "withdrawn_unpaid": withdrawn_unpaid,
        "totals": totals,
    }


def close_course_records(learner_id, reason, actor=None, now=None):
    """Close a course and handle future lessons, offers, waitlists, shares, and callbacks."""
    from academy.models import FamilyAccess
    from academy.portraits import end_course
    from timetable import services as tt
    from timetable.models import Lesson, WaitEntry

    now = now or timezone.now()
    summary = {
        "cancelled_future": 0,
        "review_in_progress": 0,
        "waitlist_cleared": 0,
        "family_revoked": 0,
        "callbacks_closed": 0,
    }
    with transaction.atomic():
        end_course(learner_id, reason)
        summary["waitlist_cleared"] = WaitEntry.objects.filter(learner_id=learner_id).delete()[0]
        summary["family_revoked"] = FamilyAccess.objects.filter(learner_id=learner_id).delete()[0]
        if reason == Learner.Exit.WITHDRAWN:
            future_ids = list(
                Lesson.objects.select_for_update()
                .filter(
                    learner_id=learner_id,
                    status__in=tt.ACTIVE_STATUSES,
                    start__gt=now,
                )
                .values_list("pk", flat=True)
            )
            for lesson_id in future_ids:
                tt.cancel_lesson(
                    lesson_id=lesson_id,
                    school=True,
                    reason="Learner withdrawn",
                    now=now,
                    actor=actor,
                )
                summary["cancelled_future"] += 1
            summary["review_in_progress"] = Lesson.objects.filter(
                learner_id=learner_id,
                status=Lesson.Status.BOOKED,
                start__lte=now,
                end__gt=now,
            ).update(
                outcome_review_needed=True,
                outcome_review_reason="Learner withdrew during lesson",
                updated_at=now,
            )
            for cb in Callback.objects.filter(
                learner_id=learner_id, outcome__in=Callback.ACTIVE_OUTCOMES
            ):
                cb.outcome = Callback.Outcome.DECLINED
                cb.note = (cb.note + " · Closed on withdrawal").strip(" ·")[:200]
                cb.updated_by = actor
                cb.save(update_fields=["outcome", "note", "updated_by", "updated_at"])
                summary["callbacks_closed"] += 1
    return summary


def schedule_callback(learner_id, reason, due_date, request_key, note="", actor=None):
    if reason not in {choice for choice, _ in Callback.Reason.choices}:
        raise ValidationError("Select a valid callback reason.")

    with transaction.atomic():
        learner = Learner.objects.get(pk=learner_id)
        existing = Callback.objects.filter(request_key=request_key).first()
        if existing is not None:
            if existing.learner_id != learner.pk:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        try:
            with transaction.atomic():
                callback = Callback.objects.create(
                    learner=learner,
                    reason=reason,
                    due_date=due_date,
                    outcome=Callback.Outcome.PENDING,
                    note=note,
                    request_key=request_key,
                    created_by=actor,
                    updated_by=actor,
                )
        except IntegrityError:
            existing = Callback.objects.get(request_key=request_key)
            if existing.learner_id != learner.pk:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        return callback, True


def update_callback_outcome(callback_id, outcome, due_date=None, note=None, actor=None):
    if outcome not in {choice for choice, _ in Callback.Outcome.choices}:
        raise ValidationError("Select a valid callback outcome.")

    with transaction.atomic():
        callback = Callback.objects.select_related("learner").get(pk=callback_id)
        if (
            callback.outcome == Callback.Outcome.DECLINED
            and outcome != Callback.Outcome.DECLINED
        ):
            raise ValidationError(
                "A declined callback cannot be reactivated; reminders remain stopped."
            )
        update_fields = ["outcome", "updated_by", "updated_at"]
        callback.outcome = outcome
        callback.updated_by = actor
        if due_date is not None:
            callback.due_date = due_date
            update_fields.append("due_date")
        if note is not None:
            callback.note = note
            update_fields.append("note")
        callback.save(update_fields=update_fields)
        return callback


def active_callback_count(today=None):
    today = today or timezone.localdate()
    return Callback.objects.filter(
        outcome__in=Callback.ACTIVE_OUTCOMES,
        due_date__lte=today,
    ).count()


def callback_dashboard(today=None):
    today = today or timezone.localdate()
    all_callbacks = list(Callback.objects.select_related("learner").order_by("due_date", "pk"))
    overdue = []
    due_today = []
    upcoming = []
    history = []

    for cb in all_callbacks:
        if cb.outcome in Callback.ACTIVE_OUTCOMES:
            if cb.due_date < today:
                overdue.append(cb)
            elif cb.due_date == today:
                due_today.append(cb)
            else:
                upcoming.append(cb)
        else:
            history.append(cb)

    history.sort(key=lambda item: (item.updated_at, item.pk), reverse=True)
    return {
        "today": today,
        "overdue": overdue,
        "due_today": due_today,
        "upcoming": upcoming,
        "history": history,
        "counts": {
            "overdue": len(overdue),
            "due_today": len(due_today),
            "upcoming": len(upcoming),
            "history": len(history),
            "actionable": len(overdue) + len(due_today),
        },
    }


def revenue_summary(*, days=30, today=None):
    """Aggregate charges, payments, modes and charge kinds independently for Revenue."""
    from datetime import timedelta

    today = today or timezone.localdate()
    cutoff = today - timedelta(days=days - 1) if days is not None else None
    overview = collections_overview(today)
    charged_total = overview["totals"]["charged_paise"]
    collected_total = overview["totals"]["collected_paise"]
    outstanding_total = overview["totals"]["outstanding_paise"]

    for row in overview["course_rows"]:
        row["collection_rate_pct"] = (
            int(round((row["collected_paise"] / row["charged_paise"]) * 100))
            if row["charged_paise"] > 0
            else 0
        )

    charges_qs = Charge.objects.filter(voided_at__isnull=True, charged_on__lte=today)
    payments_qs = Payment.objects.filter(status=Payment.Status.CONFIRMED, paid_on__lte=today)
    if cutoff is not None:
        charges_qs = charges_qs.filter(charged_on__gte=cutoff)
        payments_qs = payments_qs.filter(paid_on__gte=cutoff)

    window_charges = list(charges_qs)
    window_payments = list(payments_qs.select_related("learner"))
    window_charged_paise = sum(c.amount_paise for c in window_charges)
    window_collected_paise = sum(p.amount_paise for p in window_payments)

    mode_buckets = {
        code: {"mode": code, "label": label, "count": 0, "amount_paise": 0}
        for code, label in Payment.Mode.choices
    }
    for payment in window_payments:
        bucket = mode_buckets.get(payment.mode)
        if bucket is not None:
            bucket["count"] += 1
            bucket["amount_paise"] += payment.amount_paise
    by_mode = list(mode_buckets.values())
    offset = 0
    for row in by_mode:
        row["arc"] = round(row["amount_paise"] * 100 / window_collected_paise, 4) if window_collected_paise else 0
        row["offset"] = -offset
        offset += row["arc"]
        row["share_pct"] = (
            int(round((row["amount_paise"] / window_collected_paise) * 100))
            if window_collected_paise > 0
            else 0
        )

    kind_buckets = {
        code: {"kind": code, "label": label, "count": 0, "amount_paise": 0}
        for code, label in Charge.Kind.choices
    }
    for charge in window_charges:
        bucket = kind_buckets.get(charge.kind)
        if bucket is not None:
            bucket["count"] += 1
            bucket["amount_paise"] += charge.amount_paise
    by_charge_kind = list(kind_buckets.values())
    for row in by_charge_kind:
        row["share_pct"] = (
            int(round((row["amount_paise"] / window_charged_paise) * 100))
            if window_charged_paise > 0
            else 0
        )

    return {
        "days": days,
        "today": today,
        "cutoff": cutoff,
        "charged_paise": charged_total,
        "collected_paise": collected_total,
        "outstanding_paise": outstanding_total,
        "collection_rate_pct": (
            int(round((collected_total / charged_total) * 100))
            if charged_total > 0
            else 0
        ),
        "window_charged_paise": window_charged_paise,
        "window_collected_paise": window_collected_paise,
        "trend": trend(window_charges, window_payments, today, cutoff),
        "paid_comparison": compare(
            Payment, "paid_on", window_collected_paise, cutoff, days, status=Payment.Status.CONFIRMED
        ),
        "bill_comparison": compare(
            Charge, "charged_on", window_charged_paise, cutoff, days, voided_at__isnull=True
        ),
        "by_mode": by_mode,
        "by_charge_kind": by_charge_kind,
        "course_rows": overview["course_rows"],
        "unpaid_learners": overview["unpaid_learners"],
        "withdrawn_unpaid": overview["withdrawn_unpaid"],
        "withdrawn_outstanding_paise": overview["totals"]["withdrawn_outstanding_paise"],
    }
