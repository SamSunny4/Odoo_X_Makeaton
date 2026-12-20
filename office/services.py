import calendar
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from core.access import phone_owner_conflict
from core.courses import COURSES
from core.forms import student_phone
from core.models import AccountAccess, CourseEnrolment, Learner
from core.roles import role_of

from .models import Callback, Charge, Installment, LicenceRecord, Payment
from .pricing import (
    additional_course_quote,
    extra_lesson_paise,
    get_course,
    get_courses,
    refresher_lesson_paise,
    upgrade_quote,
)
from core.templatetags.core_money import rupees
from .validators import MAX_AMOUNT_PAISE
from .revenue import allocate_payments_by_course, compare, trend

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


_UNSET = object()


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
    preferred_instructor=_UNSET,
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
                same_digits = student_phone(old_phone) == student_phone(normalized)
                if hasattr(learner, "registration") and not same_digits:
                    raise ValidationError({
                        "phone": "Phone number is the sign-in username for this registered account and cannot be changed here."
                    })
                if learner.user_id and not same_digits:
                    conflict = phone_owner_conflict(
                        normalized,
                        exclude_learner_id=learner.pk,
                        exclude_user_id=learner.user_id,
                    )
                    if conflict:
                        raise ValidationError({"phone": conflict})
                learner.phone = normalized
                update_fields.append("phone")
                if learner.user_id and not hasattr(learner, "registration"):
                    if not same_digits:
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
        if preferred_instructor is not _UNSET:
            learner.preferred_instructor = preferred_instructor
            update_fields.append("preferred_instructor")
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


def ensure_primary_enrolment(learner):
    """Ensure a CourseEnrolment row exists mirroring the learner's primary course."""
    if learner.stage != Learner.Stage.ENROLLED:
        return None
    primary = CourseEnrolment.objects.filter(learner=learner, is_primary=True).first()
    if primary is not None:
        return primary
    existing = CourseEnrolment.objects.filter(learner=learner, course_code=learner.course_code).first()
    if existing is not None:
        existing.is_primary = True
        existing.save(update_fields=["is_primary"])
        return existing
    initial = Charge.objects.filter(
        learner=learner, kind=Charge.Kind.INITIAL, course_code=learner.course_code, voided_at__isnull=True
    ).first()
    return CourseEnrolment.objects.create(
        learner=learner,
        course_code=learner.course_code,
        is_primary=True,
        added_credits=learner.added_credits,
        course_exit=learner.course_exit,
        price_charged_paise=initial.amount_paise if initial else (get_course(learner.course_code) or {}).get("price_paise", 0),
    )


def learner_enrolments(learner):
    """Return all course enrolment summaries (primary first, then additional courses)."""
    if learner.stage != Learner.Stage.ENROLLED:
        return []
    from timetable.services import _credit_totals

    courses = get_courses()
    rows = list(CourseEnrolment.objects.filter(learner=learner).order_by("-is_primary", "enrolled_at", "pk"))
    primary_row = next((r for r in rows if r.is_primary or r.course_code == learner.course_code), None)
    secondary_rows = [r for r in rows if r is not primary_row]

    items = []
    primary_course = courses.get(learner.course_code, {"label": learner.course_code, "included": 0})
    primary_totals = _credit_totals(learner)
    primary_upgrade = upgrade_quote(learner, primary_row) if learner.course_code == "car" else None
    items.append({
        "enrolment": primary_row,
        "enrolment_id": primary_row.pk if primary_row else None,
        "course_code": learner.course_code,
        "label": primary_course["label"],
        "is_primary": True,
        "course_exit": learner.course_exit,
        "included": primary_course["included"],
        "added": learner.added_credits,
        **primary_totals,
        "price_charged_paise": primary_row.price_charged_paise if primary_row else primary_course.get("price_paise", 0),
        "discount_paise": primary_row.discount_paise if primary_row else 0,
        "upgraded_from_code": primary_row.upgraded_from_code if primary_row else "",
        "upgrade_quote": primary_upgrade,
        "extra_lesson_paise": extra_lesson_paise(learner.course_code),
    })
    for enr in secondary_rows:
        course = courses.get(enr.course_code, {"label": enr.course_code, "included": 0})
        totals = _credit_totals(learner, enrolment=enr)
        items.append({
            "enrolment": enr,
            "enrolment_id": enr.pk,
            "course_code": enr.course_code,
            "label": course["label"],
            "is_primary": False,
            "course_exit": enr.course_exit,
            "included": course["included"],
            "added": enr.added_credits,
            **totals,
            "price_charged_paise": enr.price_charged_paise,
            "discount_paise": enr.discount_paise,
            "upgraded_from_code": enr.upgraded_from_code,
            "upgrade_quote": upgrade_quote(learner, enr) if enr.course_code == "car" else None,
            "extra_lesson_paise": extra_lesson_paise(enr.course_code),
        })
    return items


def enrol_learner(learner_id, request_key=None, charged_on=None, actor=None):
    with transaction.atomic():
        learner = Learner.objects.get(pk=learner_id)
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn.")
        if learner.course_code not in COURSES:
            raise ValidationError("Selected course is not available.")

        if learner.stage == Learner.Stage.ENROLLED:
            existing = Charge.objects.filter(
                learner=learner, kind=Charge.Kind.INITIAL, course_code=learner.course_code
            ).first()
            if existing is None:
                course = get_course(learner.course_code)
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
            ensure_primary_enrolment(learner)
            return learner, existing, False

        key = request_key or f"initial-learner-{learner.pk}"
        conflict = Charge.objects.filter(request_key=key).first()
        if conflict is not None and conflict.learner_id != learner.pk:
            raise ValidationError("Invalid form submission key. Please reload and try again.")

        course = get_course(learner.course_code)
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
            charge = Charge.objects.get(learner=learner, kind=Charge.Kind.INITIAL, course_code=learner.course_code)
            ensure_primary_enrolment(learner)
            return learner, charge, False

        ensure_primary_enrolment(learner)
        Callback.objects.filter(
            learner=learner,
            reason=Callback.Reason.ENQUIRY,
            outcome__in=Callback.ACTIVE_OUTCOMES,
        ).update(outcome=Callback.Outcome.REACHED, updated_by=actor, updated_at=timezone.now())
        create_default_installments(learner, base_date=charge.charged_on, actor=actor)
        return learner, charge, True


def enrol_additional_course(learner_id, course_code, *, request_key=None, charged_on=None, actor=None):
    """Add a second course (e.g. Car Learner after Two-Wheeler) to an existing learner account."""
    charged_on = charged_on or timezone.localdate()
    if charged_on > timezone.localdate():
        raise ValidationError("Charge date cannot be in the future.")
    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn.")
        if learner.stage != Learner.Stage.ENROLLED:
            raise ValidationError("Enrol the learner in their primary course first.")
        key = request_key or f"enrol2-{learner.pk}-{course_code}"
        existing_charge = Charge.objects.filter(request_key=key).first()
        if existing_charge is not None:
            if existing_charge.learner_id != learner.pk or existing_charge.course_code != course_code:
                raise ValidationError("Invalid form submission key. Please reload and try again.")
            enr = CourseEnrolment.objects.filter(learner=learner, course_code=course_code).first()
            return enr, existing_charge, False

        ensure_primary_enrolment(learner)
        quote = additional_course_quote(learner, course_code)
        enrolment = CourseEnrolment.objects.create(
            learner=learner,
            course_code=course_code,
            is_primary=False,
            price_charged_paise=quote["net_price_paise"],
            discount_paise=quote["discount_paise"],
        )
        label = f"{quote['label']} course fee"
        if quote["discount_paise"] > 0:
            label = f"{label} (combo -{rupees(quote['discount_paise'])})"
        try:
            with transaction.atomic():
                charge = Charge.objects.create(
                    learner=learner,
                    kind=Charge.Kind.INITIAL,
                    course_code=course_code,
                    label=label[:100],
                    amount_paise=quote["net_price_paise"],
                    charged_on=charged_on,
                    request_key=key,
                    created_by=actor,
                )
        except IntegrityError:
            raise ValidationError(f"Already enrolled in {quote['label']}.")

        # Append installment milestones for the added course fee.
        total = quote["net_price_paise"]
        if course_code == "refresh":
            Installment.objects.create(
                learner=learner,
                course_code=course_code,
                label=f"{quote['label']} lesson fee",
                amount_paise=total,
                due_date=charged_on,
                created_by=actor,
            )
        else:
            first = total // 2
            second = total - first
            lesson_gate = 5 if course_code == "two" else 10
            Installment.objects.create(
                learner=learner,
                course_code=course_code,
                label=f"{quote['label']} deposit (50%)",
                amount_paise=first,
                due_date=charged_on,
                created_by=actor,
            )
            if second > 0:
                Installment.objects.create(
                    learner=learner,
                    course_code=course_code,
                    label=f"{quote['label']} balance before Lesson {lesson_gate}",
                    amount_paise=second,
                    due_date=charged_on + timedelta(days=14),
                    before_lesson=lesson_gate,
                    created_by=actor,
                )
        return enrolment, charge, True


def upgrade_course_to_plus(learner_id, *, enrolment_id=None, request_key=None, charged_on=None, actor=None):
    """Upgrade an enrolled Car Learner course to Car + Licence, charging only the difference."""
    charged_on = charged_on or timezone.localdate()
    if charged_on > timezone.localdate():
        raise ValidationError("Charge date cannot be in the future.")
    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn.")
        if learner.stage != Learner.Stage.ENROLLED:
            raise ValidationError("Only enrolled Car Learner accounts can be upgraded.")
        ensure_primary_enrolment(learner)
        key = request_key or f"upgrade-{learner.pk}-plus"
        existing_charge = Charge.objects.filter(request_key=key).first()
        if existing_charge is not None:
            if existing_charge.learner_id != learner.pk or existing_charge.kind != Charge.Kind.UPGRADE:
                raise ValidationError("Invalid form submission key. Please reload and try again.")
            enr = CourseEnrolment.objects.filter(learner=learner, course_code="plus").first()
            return enr, existing_charge, False

        target = None
        if enrolment_id is not None:
            target = CourseEnrolment.objects.select_for_update().get(pk=enrolment_id, learner=learner)
        else:
            target = CourseEnrolment.objects.select_for_update().filter(learner=learner, course_code="car").first()
        if target is None or target.course_code != "car":
            raise ValidationError("This learner does not have a Car Learner enrolment to upgrade.")
        quote = upgrade_quote(learner, target)
        if quote is None:
            raise ValidationError("Upgrade to Car + Licence is not available for this learner.")

        charge = None
        if quote["diff_paise"] > 0:
            charge = Charge.objects.create(
                learner=learner,
                kind=Charge.Kind.UPGRADE,
                course_code="plus",
                label="Upgrade: Car Learner → Car + Licence",
                amount_paise=quote["diff_paise"],
                charged_on=charged_on,
                request_key=key,
                created_by=actor,
            )
            if learner.installments.exists():
                Installment.objects.create(
                    learner=learner,
                    course_code="plus",
                    label="Upgrade balance (Car + Licence)",
                    amount_paise=quote["diff_paise"],
                    due_date=charged_on,
                    created_by=actor,
                )

        target.course_code = "plus"
        target.upgraded_from_code = "car"
        target.price_charged_paise += quote["diff_paise"]
        target.course_exit = ""
        target.save(update_fields=["course_code", "upgraded_from_code", "price_charged_paise", "course_exit"])
        if target.is_primary:
            learner.course_code = "plus"
            learner.course_exit = ""
            learner.save(update_fields=["course_code", "course_exit"])
        return target, charge, True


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
        def _resolve_charge_enrolment(target_code):
            matched = CourseEnrolment.objects.filter(
                learner=learner, course_code=target_code
            ).first()
            if matched is None and target_code == "car":
                matched = CourseEnrolment.objects.filter(
                    learner=learner, course_code="plus", upgraded_from_code="car"
                ).first()
            return matched if (matched is not None and not matched.is_primary) else None

        if charge.kind == Charge.Kind.INITIAL:
            target_code = charge.course_code or learner.course_code
            secondary = _resolve_charge_enrolment(target_code)
            lesson_q = (
                Q(enrolment=secondary)
                if secondary is not None
                else (Q(enrolment__isnull=True) | Q(enrolment__is_primary=True))
            )
            if learner.lessons.filter(
                lesson_q,
                purpose="practice",
                status__in=["booked", "needs_reschedule", "completed", "late_cancelled", "no_show"],
            ).exists():
                raise ValidationError("Cannot void the initial course fee after lessons are booked or used.")
        if charge.kind == Charge.Kind.UPGRADE:
            if learner.lessons.filter(
                purpose="test",
                status__in=["booked", "needs_reschedule", "completed", "late_cancelled", "no_show"],
            ).exists():
                raise ValidationError("Cannot void an upgrade charge after a driving test slot is booked or used.")
        if charge.kind in (Charge.Kind.EXTRA, Charge.Kind.REFRESHER):
            from timetable.services import _credit_totals
            target_code = charge.course_code or learner.course_code
            secondary = _resolve_charge_enrolment(target_code)
            if secondary is not None:
                if _credit_totals(learner, enrolment=secondary)["available"] <= 0:
                    raise ValidationError("Cannot void this add-on charge because the credit is already reserved or used.")
                CourseEnrolment.objects.filter(pk=secondary.pk, added_credits__gt=0).update(
                    added_credits=F("added_credits") - 1
                )
            else:
                if _credit_totals(learner)["available"] <= 0:
                    raise ValidationError("Cannot void this add-on charge because the credit is already reserved or used.")
                Learner.objects.filter(pk=learner.pk, added_credits__gt=0).update(
                    added_credits=F("added_credits") - 1
                )
                CourseEnrolment.objects.filter(learner=learner, is_primary=True, added_credits__gt=0).update(
                    added_credits=F("added_credits") - 1
                )
        charge.voided_at = timezone.now()
        charge.voided_by = actor
        charge.void_reason = clean[:200]
        charge.save(update_fields=["voided_at", "voided_by", "void_reason"])
        return charge


def add_extra_charge(learner_id, kind, charged_on, request_key, actor=None, *, course_code=None):
    if charged_on > timezone.localdate():
        raise ValidationError("Charge date cannot be in the future.")
    if kind not in (Charge.Kind.EXTRA, Charge.Kind.REFRESHER):
        raise ValidationError("Select a valid add-on charge.")

    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This learner has withdrawn.")
        if learner.stage != Learner.Stage.ENROLLED:
            raise ValidationError("Extra lessons can only be added for enrolled learners.")

        target_code = course_code or learner.course_code
        secondary = None
        if target_code != learner.course_code:
            secondary = CourseEnrolment.objects.select_for_update().filter(
                learner=learner, course_code=target_code, is_primary=False
            ).first()
            if secondary is None:
                raise ValidationError("The learner is not enrolled in the selected course.")
            if secondary.course_exit == Learner.Exit.WITHDRAWN:
                raise ValidationError("This course enrolment has been withdrawn.")

        refresher_paise = refresher_lesson_paise()
        refresher_rupees = rupees(refresher_paise)
        if kind == Charge.Kind.EXTRA and target_code == "refresh":
            raise ValidationError(
                f"Use an additional refresher lesson ({refresher_rupees}) for refresher learners."
            )
        if kind == Charge.Kind.REFRESHER and target_code != "refresh":
            raise ValidationError(
                f"Additional refresher lessons ({refresher_rupees}) apply only to refresher learners."
            )

        if kind == Charge.Kind.REFRESHER:
            label, amount_paise = "Additional refresher lesson", refresher_paise
        else:
            course = get_course(target_code)
            label = f"Extra practical lesson ({course['label']})" if secondary else "Extra practical lesson"
            amount_paise = extra_lesson_paise(target_code)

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
                    course_code=target_code,
                    label=label[:100],
                    amount_paise=amount_paise,
                    charged_on=charged_on,
                    request_key=request_key,
                    created_by=actor,
                )
                if secondary is not None:
                    CourseEnrolment.objects.filter(pk=secondary.pk).update(
                        added_credits=F("added_credits") + 1
                    )
                    if secondary.course_exit == Learner.Exit.COMPLETED:
                        secondary.course_exit = ""
                        secondary.save(update_fields=["course_exit"])
                else:
                    Learner.objects.filter(pk=learner.pk).update(
                        added_credits=F("added_credits") + 1
                    )
                    CourseEnrolment.objects.filter(learner=learner, is_primary=True).update(
                        added_credits=F("added_credits") + 1
                    )
                    if learner.course_exit == Learner.Exit.COMPLETED:
                        learner.course_exit = ""
                        learner.save(update_fields=["course_exit"])
                        CourseEnrolment.objects.filter(learner=learner, is_primary=True).update(
                            course_exit=""
                        )
        except IntegrityError:
            existing = Charge.objects.get(request_key=request_key)
            if existing.learner_id != learner.pk or existing.kind != kind:
                raise ValidationError(
                    "Invalid form submission key. Please reload and try again."
                )
            return existing, False

        return charge, True


def collections_overview(today=None):
    from collections import defaultdict

    today = today or timezone.localdate()
    all_charges = list(
        Charge.objects.filter(voided_at__isnull=True, charged_on__lte=today)
        .select_related("learner")
        .order_by("charged_on", "pk")
    )
    all_payments = list(
        Payment.objects.filter(status=Payment.Status.CONFIRMED, paid_on__lte=today)
        .select_related("learner")
        .order_by("paid_on", "pk")
    )
    charge_by_learner = defaultdict(int)
    charge_by_learner_course = defaultdict(lambda: defaultdict(int))
    for charge in all_charges:
        code = charge.course_code or charge.learner.course_code
        charge_by_learner[charge.learner_id] += charge.amount_paise
        charge_by_learner_course[charge.learner_id][code] += charge.amount_paise

    payment_by_learner = defaultdict(int)
    payment_by_learner_course = defaultdict(lambda: defaultdict(int))
    for payment, code, amount in allocate_payments_by_course(all_charges, all_payments):
        payment_by_learner[payment.learner_id] += amount
        payment_by_learner_course[payment.learner_id][code] += amount

    courses = get_courses()
    course_totals = {
        code: {
            "code": code,
            "label": course["label"],
            "enrolled_count": 0,
            "charged_paise": 0,
            "collected_paise": 0,
            "outstanding_paise": 0,
        }
        for code, course in courses.items()
    }
    unpaid_learners = []
    withdrawn_unpaid = []

    learners = list(Learner.objects.filter(stage=Learner.Stage.ENROLLED).order_by("name", "pk"))
    extra_enrol_codes = defaultdict(set)
    for lid, code in CourseEnrolment.objects.filter(learner__in=learners, is_primary=False).values_list(
        "learner_id", "course_code"
    ):
        extra_enrol_codes[lid].add(code)

    for learner in learners:
        charged = charge_by_learner.get(learner.pk, 0)
        collected = payment_by_learner.get(learner.pk, 0)
        outstanding = charged - collected
        is_withdrawn = learner.course_exit == Learner.Exit.WITHDRAWN
        learner_codes = {learner.course_code} | extra_enrol_codes.get(learner.pk, set()) | set(
            charge_by_learner_course.get(learner.pk, {}).keys()
        ) | set(payment_by_learner_course.get(learner.pk, {}).keys())
        for code in learner_codes:
            bucket = course_totals.get(code)
            if bucket is None:
                continue
            if code == learner.course_code or code in extra_enrol_codes.get(learner.pk, set()):
                bucket["enrolled_count"] += 1
            c_amt = charge_by_learner_course.get(learner.pk, {}).get(code, 0)
            p_amt = payment_by_learner_course.get(learner.pk, {}).get(code, 0)
            bucket["charged_paise"] += c_amt
            bucket["collected_paise"] += p_amt
            if not is_withdrawn:
                bucket["outstanding_paise"] += max(0, c_amt - p_amt)
        if outstanding > 0:
            row = {
                "learner": learner,
                "course_label": courses.get(learner.course_code, {}).get(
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
        "photo_kept": False,
    }
    with transaction.atomic():
        other_active = (
            reason == Learner.Exit.COMPLETED
            and CourseEnrolment.objects.filter(learner_id=learner_id, is_primary=False, course_exit="").exists()
        )
        end_course(learner_id, reason, keep_photo=other_active)
        summary["photo_kept"] = other_active
        if reason == Learner.Exit.WITHDRAWN:
            CourseEnrolment.objects.filter(learner_id=learner_id).update(course_exit=reason)
        else:
            CourseEnrolment.objects.filter(learner_id=learner_id, is_primary=True).update(course_exit=reason)
        if not other_active:
            summary["waitlist_cleared"] = WaitEntry.objects.filter(learner_id=learner_id).delete()[0]
        summary["family_revoked"] = (
            0 if other_active else FamilyAccess.objects.filter(learner_id=learner_id).delete()[0]
        )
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
                    cancel_booking=True,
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


def close_single_course_enrolment(learner_id, enrolment_id, reason, actor=None, now=None):
    """Close or withdraw a single secondary CourseEnrolment without affecting other active courses."""
    from timetable import services as tt
    from timetable.models import Lesson

    if reason not in Learner.Exit.values:
        raise ValidationError("Choose a valid closure reason.")
    now = now or timezone.now()
    summary = {"cancelled_future": 0, "review_in_progress": 0}
    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        enrolment = CourseEnrolment.objects.select_for_update().get(pk=enrolment_id, learner=learner)
        if enrolment.is_primary:
            if reason == Learner.Exit.WITHDRAWN and learner.enrolments.filter(is_primary=False, course_exit="").exists():
                raise ValidationError("Use the account withdrawal action to close all courses.")
            return close_course_records(learner.pk, reason, actor=actor, now=now)
        if enrolment.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("This course enrolment has already been withdrawn.")
        enrolment.course_exit = reason
        enrolment.save(update_fields=["course_exit"])
        if learner.course_exit and not learner.enrolments.filter(is_primary=False, course_exit="").exists():
            from academy.models import FamilyAccess
            from academy.portraits import end_course
            from timetable.models import WaitEntry

            end_course(learner.pk, learner.course_exit)
            WaitEntry.objects.filter(learner=learner).delete()
            FamilyAccess.objects.filter(learner=learner).delete()
        if reason == Learner.Exit.WITHDRAWN:
            future_ids = list(
                Lesson.objects.select_for_update()
                .filter(
                    learner_id=learner_id,
                    enrolment=enrolment,
                    status__in=tt.ACTIVE_STATUSES,
                    start__gt=now,
                )
                .values_list("pk", flat=True)
            )
            for lesson_id in future_ids:
                tt.cancel_lesson(
                    lesson_id=lesson_id,
                    school=True,
                    cancel_booking=True,
                    reason=f"Dropped {enrolment.get_course_code_display()}",
                    now=now,
                    actor=actor,
                )
                summary["cancelled_future"] += 1
            summary["review_in_progress"] = Lesson.objects.filter(
                learner_id=learner_id,
                enrolment=enrolment,
                status=Lesson.Status.BOOKED,
                start__lte=now,
                end__gt=now,
            ).update(
                outcome_review_needed=True,
                outcome_review_reason=f"Course dropped during lesson ({enrolment.get_course_code_display()})",
                updated_at=now,
            )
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


GST_RATES = (5, 12, 18)
TAXABLE_CHARGE_KINDS = frozenset(
    {Charge.Kind.INITIAL, Charge.Kind.UPGRADE, Charge.Kind.EXTRA, Charge.Kind.REFRESHER, Charge.Kind.SCHOOL}
)


def create_default_installments(learner, *, base_date=None, actor=None, replace=False):
    from collections import defaultdict

    if learner.stage != Learner.Stage.ENROLLED or learner.course_code not in COURSES:
        raise ValidationError("Installment plans apply only to enrolled learners.")
    if learner.course_exit == Learner.Exit.WITHDRAWN:
        raise ValidationError("This learner has withdrawn.")
    base_date = base_date or timezone.localdate()
    with transaction.atomic():
        if not replace and learner.installments.exists():
            return []
        billed_by_course = defaultdict(int)
        for charge in Charge.objects.filter(learner=learner, voided_at__isnull=True):
            code = charge.course_code or learner.course_code
            billed_by_course[code] += charge.amount_paise
        secondary_codes = list(
            CourseEnrolment.objects.filter(learner=learner, is_primary=False)
            .exclude(course_exit=Learner.Exit.WITHDRAWN)
            .values_list("course_code", flat=True)
        )
        courses = get_courses()
        specs = []
        if not secondary_codes:
            total = sum(billed_by_course.values()) or courses[learner.course_code]["price_paise"]
            if learner.course_code == "refresh":
                specs.append((learner.course_code, "Course fee (full)", total, base_date, None))
            else:
                first = total // 2
                second = total - first
                lesson_gate = 5 if learner.course_code == "two" else 10
                specs.append((learner.course_code, "Enrolment deposit (50%)", first, base_date, None))
                specs.append((
                    learner.course_code,
                    f"Balance before Lesson {lesson_gate}",
                    second,
                    base_date + timedelta(days=14),
                    lesson_gate,
                ))
        else:
            ordered_codes = [learner.course_code, *secondary_codes]
            for code in ordered_codes:
                total = billed_by_course.get(code, 0)
                if total <= 0:
                    continue
                label = courses.get(code, {}).get("label", code)
                if code == "refresh":
                    specs.append((code, f"{label} lesson fee", total, base_date, None))
                else:
                    first = total // 2
                    second = total - first
                    lesson_gate = 5 if code == "two" else 10
                    specs.append((code, f"{label} deposit (50%)", first, base_date, None))
                    specs.append((
                        code,
                        f"{label} balance before Lesson {lesson_gate}",
                        second,
                        base_date + timedelta(days=14),
                        lesson_gate,
                    ))
        if replace:
            learner.installments.all().delete()
        created = [
            Installment.objects.create(
                learner=learner,
                course_code=code,
                label=label,
                amount_paise=amount,
                due_date=due_date,
                before_lesson=before_lesson,
                created_by=actor,
            )
            for code, label, amount, due_date, before_lesson in specs
            if amount > 0
        ]
        return created


def installment_status(
    learner,
    today=None,
    *,
    rows=None,
    collected_paise=None,
    completed_lessons=None,
    used_lessons=None,
    completed_by_course=None,
    used_by_course=None,
):
    from collections import defaultdict

    today = today or timezone.localdate()
    if rows is None:
        rows = list(learner.installments.all().order_by("due_date", "before_lesson", "pk"))
    if not rows:
        return {
            "rows": [],
            "overdue_count": 0,
            "overdue_paise": 0,
            "next_due": None,
            "scheduled_paise": 0,
            "paid_on_plan_paise": 0,
            "remaining_plan_paise": 0,
        }
    if collected_paise is None:
        collected_paise = ledger_totals(learner)["collected_paise"]
    if completed_by_course is None or used_by_course is None:
        if completed_lessons is not None and used_lessons is not None:
            completed_by_course = {learner.course_code: completed_lessons}
            used_by_course = {learner.course_code: used_lessons}
        else:
            from timetable.models import Lesson

            completed_by_course = defaultdict(int)
            used_by_course = defaultdict(int)
            for status, enr_code in Lesson.objects.filter(
                learner=learner, purpose=Lesson.Purpose.PRACTICE
            ).values_list("status", "enrolment__course_code"):
                code = enr_code or learner.course_code
                if status in (Lesson.Status.COMPLETED, Lesson.Status.LATE_CANCELLED, Lesson.Status.NO_SHOW):
                    used_by_course[code] += 1
                    if status == Lesson.Status.COMPLETED:
                        completed_by_course[code] += 1

    pool = max(0, collected_paise)
    enriched = []
    overdue_count = 0
    overdue_paise = 0
    next_due = None
    scheduled_paise = 0
    paid_on_plan_paise = 0
    for item in rows:
        paid = min(pool, item.amount_paise)
        pool -= paid
        remaining = item.amount_paise - paid
        scheduled_paise += item.amount_paise
        paid_on_plan_paise += paid
        target_code = item.course_code or learner.course_code
        comp_count = completed_by_course.get(target_code, 0)
        used_count = used_by_course.get(target_code, 0)
        due_by_lesson = bool(
            item.before_lesson
            and (comp_count >= item.before_lesson - 1 or used_count >= item.before_lesson)
        )
        if remaining == 0:
            state = "paid"
            state_label = "Paid"
        elif item.due_date < today or due_by_lesson:
            state = "overdue"
            state_label = "Overdue"
            overdue_count += 1
            overdue_paise += remaining
        elif item.due_date == today:
            state = "due_today"
            state_label = "Due today"
        elif paid > 0:
            state = "partial"
            state_label = "Partial"
        else:
            state = "upcoming"
            state_label = "Upcoming"
        entry = {
            "installment": item,
            "paid_paise": paid,
            "remaining_paise": remaining,
            "state": state,
            "state_label": state_label,
            "due_by_lesson": due_by_lesson,
        }
        if remaining > 0 and next_due is None:
            next_due = entry
        enriched.append(entry)

    return {
        "rows": enriched,
        "overdue_count": overdue_count,
        "overdue_paise": overdue_paise,
        "next_due": next_due,
        "scheduled_paise": scheduled_paise,
        "paid_on_plan_paise": paid_on_plan_paise,
        "remaining_plan_paise": scheduled_paise - paid_on_plan_paise,
    }


def overdue_installment_summary(today=None):
    from collections import defaultdict
    from timetable.models import Lesson

    today = today or timezone.localdate()
    all_rows = list(
        Installment.objects.filter(learner__stage=Learner.Stage.ENROLLED)
        .exclude(learner__course_exit=Learner.Exit.WITHDRAWN)
        .select_related("learner")
        .order_by("learner_id", "due_date", "before_lesson", "pk")
    )
    if not all_rows:
        return {"learners": 0, "paise": 0, "by_learner": {}}

    grouped = defaultdict(list)
    learners = {}
    for row in all_rows:
        grouped[row.learner_id].append(row)
        learners[row.learner_id] = row.learner

    learner_ids = list(grouped.keys())
    paid_map = dict(
        Payment.objects.filter(
            learner_id__in=learner_ids,
            status=Payment.Status.CONFIRMED,
            paid_on__lte=today,
        )
        .values("learner_id")
        .annotate(total=Sum("amount_paise"))
        .values_list("learner_id", "total")
    )
    completed_map = defaultdict(lambda: defaultdict(int))
    used_map = defaultdict(lambda: defaultdict(int))
    for lid, st, enr_code in Lesson.objects.filter(
        learner_id__in=learner_ids,
        purpose=Lesson.Purpose.PRACTICE,
        status__in=(Lesson.Status.COMPLETED, Lesson.Status.LATE_CANCELLED, Lesson.Status.NO_SHOW),
    ).values_list("learner_id", "status", "enrolment__course_code"):
        code = enr_code or learners[lid].course_code
        used_map[lid][code] += 1
        if st == Lesson.Status.COMPLETED:
            completed_map[lid][code] += 1

    by_learner = {}
    for lid, rows in grouped.items():
        info = installment_status(
            learners[lid],
            today=today,
            rows=rows,
            collected_paise=paid_map.get(lid, 0),
            completed_by_course=completed_map[lid],
            used_by_course=used_map[lid],
        )
        if info["overdue_paise"] > 0:
            by_learner[lid] = info["overdue_paise"]

    return {
        "learners": len(by_learner),
        "paise": sum(by_learner.values()),
        "by_learner": by_learner,
    }


def gst_breakdown(charges, rate_pct=18):
    if rate_pct not in GST_RATES:
        rate_pct = 18
    taxable_gross = sum(c.amount_paise for c in charges if c.kind in TAXABLE_CHARGE_KINDS)
    exempt_paise = sum(c.amount_paise for c in charges if c.kind == Charge.Kind.GOV)
    divisor = 100 + rate_pct
    base_paise = (taxable_gross * 100 + divisor // 2) // divisor
    gst_total_paise = taxable_gross - base_paise
    cgst_paise = gst_total_paise // 2
    sgst_paise = gst_total_paise - cgst_paise
    return {
        "rate_pct": rate_pct,
        "rate_half": f"{rate_pct / 2:g}",
        "taxable_gross_paise": taxable_gross,
        "base_paise": base_paise,
        "gst_total_paise": gst_total_paise,
        "cgst_paise": cgst_paise,
        "sgst_paise": sgst_paise,
        "exempt_paise": exempt_paise,
        "total_paise": taxable_gross + exempt_paise,
    }
