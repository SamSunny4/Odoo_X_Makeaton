"""Live course fee, default credit, and per-learner credit control helpers."""

from __future__ import annotations

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import OperationalError, ProgrammingError, transaction
from django.db.models import Count, Q

from core.courses import COURSES
from core.models import CourseEnrolment, Learner

from .models import CourseSetting, SchoolFeeSetting

DEFAULT_EXTRA_LESSON_PAISE = 45000
DEFAULT_COMBO_DISCOUNT_PAISE = 0
DEFAULT_FREE_CANCEL_HOURS = 3
FULL_COURSE_CODES = ("two", "car", "plus")


def _clear_ai_snapshot() -> None:
    cache.delete("fg_ai_school_snapshot")


def get_courses() -> dict[str, dict]:
    """Return effective course definitions (defaults overlaid with admin DB overrides)."""
    fee_defaults = get_fee_settings()
    default_extra = fee_defaults["extra_lesson_paise"]
    merged = {code: dict(info) for code, info in COURSES.items()}
    overrides = {}
    try:
        for row in CourseSetting.objects.all():
            if row.code in merged:
                overrides[row.code] = row
                merged[row.code].update(
                    {
                        "label": row.label,
                        "minutes": row.minutes,
                        "included": row.included_credits,
                        "price_paise": row.price_paise,
                        "inclusions": row.inclusions,
                    }
                )
    except (OperationalError, ProgrammingError):
        pass
    for code, info in merged.items():
        if code == "refresh":
            info["extra_lesson_paise"] = info["price_paise"]
        else:
            row = overrides.get(code)
            custom_extra = getattr(row, "extra_lesson_paise", None)
            info["extra_lesson_paise"] = custom_extra if custom_extra is not None else default_extra
            info["custom_extra_lesson_paise"] = custom_extra
    return merged


def get_course(code: str) -> dict | None:
    return get_courses().get(code)


def get_fee_settings() -> dict:
    try:
        row = SchoolFeeSetting.objects.filter(pk=1).first()
        if row is not None:
            return {
                "extra_lesson_paise": row.extra_lesson_paise,
                "combo_discount_paise": row.combo_discount_paise,
                "free_cancel_hours": row.free_cancel_hours,
            }
    except (OperationalError, ProgrammingError):
        pass
    return {
        "extra_lesson_paise": DEFAULT_EXTRA_LESSON_PAISE,
        "combo_discount_paise": DEFAULT_COMBO_DISCOUNT_PAISE,
        "free_cancel_hours": DEFAULT_FREE_CANCEL_HOURS,
    }


def extra_lesson_paise(course_code: str | None = None) -> int:
    if course_code:
        course = get_course(course_code)
        if course is not None:
            return course["extra_lesson_paise"]
    return get_fee_settings()["extra_lesson_paise"]


def combo_discount_paise() -> int:
    return get_fee_settings()["combo_discount_paise"]


def refresher_lesson_paise() -> int:
    return get_courses()["refresh"]["price_paise"]


def free_cancel_hours() -> int:
    return get_fee_settings()["free_cancel_hours"]


def credit_accounts():
    """Aggregate primary-course credits so the dashboard includes every enrolled learner."""
    from timetable.services import RESERVED_STATUSES, USED_STATUSES

    primary_practice = Q(lessons__purpose="practice") & (
        Q(lessons__enrolment__isnull=True) | Q(lessons__enrolment__is_primary=True)
    )
    return (
        Learner.objects.filter(stage=Learner.Stage.ENROLLED)
        .exclude(course_exit=Learner.Exit.WITHDRAWN)
        .annotate(
            reserved=Count("lessons", filter=primary_practice & Q(lessons__status__in=RESERVED_STATUSES)),
            used=Count("lessons", filter=primary_practice & Q(lessons__status__in=USED_STATUSES)),
        )
    )


def secondary_credit_accounts():
    """Aggregate secondary CourseEnrolment credits for multi-course learners."""
    from timetable.services import RESERVED_STATUSES, USED_STATUSES

    practice = Q(lessons__purpose="practice")
    return (
        CourseEnrolment.objects.filter(is_primary=False, learner__stage=Learner.Stage.ENROLLED)
        .exclude(course_exit=Learner.Exit.WITHDRAWN)
        .exclude(learner__course_exit=Learner.Exit.WITHDRAWN)
        .select_related("learner")
        .annotate(
            reserved=Count("lessons", filter=practice & Q(lessons__status__in=RESERVED_STATUSES)),
            used=Count("lessons", filter=practice & Q(lessons__status__in=USED_STATUSES)),
        )
    )


def _check_credit_limits(limits):
    for person in credit_accounts():
        required = person.used + person.reserved - person.added_credits
        if person.course_code in limits and limits[person.course_code] < required:
            raise ValidationError(
                f"{person.name} needs at least {required} default credits for used and reserved lessons."
            )
    for enr in secondary_credit_accounts():
        required = enr.used + enr.reserved - enr.added_credits
        if enr.course_code in limits and limits[enr.course_code] < required:
            raise ValidationError(
                f"{enr.learner.name} ({enr.get_course_code_display()}) needs at least {required} default credits for used and reserved lessons."
            )


def save_course_settings(rows: list[dict], *, actor=None, check_discount: int | None = None) -> None:
    """Atomically save validated admin course fee and credit overrides."""
    with transaction.atomic():
        _check_credit_limits({row["code"]: row["included"] for row in rows})
        current_discount = combo_discount_paise() if check_discount is None else check_discount
        for row in rows:
            code = row["code"]
            if code not in COURSES:
                raise ValidationError(f"Unknown course code: {code}")
            if code in FULL_COURSE_CODES and current_discount >= row["price_paise"]:
                raise ValidationError(
                    f"Combo discount cannot equal or exceed the {row['label']} fee."
                )
            extra_val = None if code == "refresh" else row.get("extra_lesson_paise")
            if extra_val is not None and extra_val <= 0:
                raise ValidationError(f"Extra lesson fee for {row['label']} must be greater than zero.")
            CourseSetting.objects.update_or_create(
                code=code,
                defaults={
                    "label": row["label"],
                    "included_credits": row["included"],
                    "minutes": row["minutes"],
                    "price_paise": row["price_paise"],
                    "extra_lesson_paise": extra_val,
                    "inclusions": row["inclusions"],
                    "updated_by": actor,
                },
            )
    _clear_ai_snapshot()


def save_school_fee_settings(
    *, extra_paise: int, free_cancel_hours: int, combo_discount: int = 0,
    min_full_price: int | None = None, actor=None,
) -> SchoolFeeSetting:
    if combo_discount < 0:
        raise ValidationError("Combo discount cannot be negative.")
    if combo_discount > 0:
        if min_full_price is None:
            courses = get_courses()
            min_full_price = min(courses[code]["price_paise"] for code in FULL_COURSE_CODES)
        if combo_discount >= min_full_price:
            raise ValidationError("Combo discount must be less than the lowest full course fee.")
    with transaction.atomic():
        obj, _ = SchoolFeeSetting.objects.update_or_create(
            pk=1,
            defaults={
                "extra_lesson_paise": extra_paise,
                "combo_discount_paise": combo_discount,
                "free_cancel_hours": free_cancel_hours,
                "updated_by": actor,
            },
        )
    _clear_ai_snapshot()
    return obj


def reset_pricing_settings() -> None:
    with transaction.atomic():
        _check_credit_limits({code: c["included"] for code, c in COURSES.items()})
        CourseSetting.objects.all().delete()
        SchoolFeeSetting.objects.all().delete()
    _clear_ai_snapshot()


def additional_course_quote(learner: Learner, course_code: str) -> dict:
    """Return pricing details (including combo discount if applicable) for adding another course."""
    if course_code not in COURSES:
        raise ValidationError("Selected course is not available.")
    if learner.stage != Learner.Stage.ENROLLED or learner.course_exit == Learner.Exit.WITHDRAWN:
        raise ValidationError("Additional courses can only be added for active enrolled learners.")
    courses = get_courses()
    enrolments = list(CourseEnrolment.objects.filter(learner=learner))
    existing_codes = {learner.course_code} | {e.course_code for e in enrolments}
    if course_code in existing_codes:
        raise ValidationError(f"Already enrolled in {courses[course_code]['label']}.")
    if course_code == "car" and "plus" in existing_codes:
        raise ValidationError("Already enrolled in Car + Licence.")
    if course_code == "plus" and "car" in existing_codes:
        raise ValidationError("Use Upgrade to Car + Licence instead of adding a duplicate car course.")

    target = courses[course_code]
    base_paise = target["price_paise"]
    existing_kinds = {courses[code]["kind"] for code in existing_codes if code in FULL_COURSE_CODES}
    already_discounted = any(e.discount_paise > 0 for e in enrolments)
    discount = 0
    if (
        course_code in FULL_COURSE_CODES
        and target["kind"] not in existing_kinds
        and existing_kinds
        and not already_discounted
    ):
        raw_discount = combo_discount_paise()
        if raw_discount > 0:
            discount = min(raw_discount, max(0, base_paise - 100))
    return {
        "course_code": course_code,
        "label": target["label"],
        "base_price_paise": base_paise,
        "discount_paise": discount,
        "net_price_paise": base_paise - discount,
        "combo_applied": discount > 0,
    }


def upgrade_quote(learner: Learner, enrolment: CourseEnrolment | None = None) -> dict | None:
    """Return price-difference quote for upgrading Car Learner to Car + Licence, or None."""
    from .models import Charge

    if learner.stage != Learner.Stage.ENROLLED or learner.course_exit == Learner.Exit.WITHDRAWN:
        return None
    enrolments = list(CourseEnrolment.objects.filter(learner=learner))
    existing_codes = {learner.course_code} | {e.course_code for e in enrolments}
    if "plus" in existing_codes:
        return None
    if enrolment is None:
        car_enrolment = next((e for e in enrolments if e.course_code == "car"), None)
        if car_enrolment is None and learner.course_code != "car":
            return None
        enrolment = car_enrolment
    elif enrolment.learner_id != learner.pk or enrolment.course_code != "car":
        return None
    if enrolment and enrolment.course_exit == Learner.Exit.WITHDRAWN:
        return None

    courses = get_courses()
    initial_charge = Charge.objects.filter(
        learner=learner, kind=Charge.Kind.INITIAL, course_code="car", voided_at__isnull=True
    ).first()
    if initial_charge:
        # Preserve any combo discount already earned on the Car Learner enrolment.
        basis_paise = initial_charge.amount_paise + (enrolment.discount_paise if enrolment else 0)
    else:
        basis_paise = courses["car"]["price_paise"]
    target_paise = courses["plus"]["price_paise"]
    diff_paise = max(0, target_paise - basis_paise)
    return {
        "enrolment_id": enrolment.pk if enrolment else None,
        "from_code": "car",
        "to_code": "plus",
        "basis_paise": basis_paise,
        "target_paise": target_paise,
        "diff_paise": diff_paise,
    }


def adjust_learner_credits(
    learner_id: int, delta: int, *, enrolment_id: int | None = None, actor=None
) -> tuple[Learner, dict]:
    """Safely add or remove practice credits for a learner's primary or secondary course."""
    if not isinstance(delta, int) or delta == 0:
        raise ValidationError("Enter a non-zero whole number of credits to add or deduct.")
    if abs(delta) > 100:
        raise ValidationError("Adjust at most 100 credits at a time.")

    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("Cannot adjust credits for a withdrawn learner.")
        if learner.stage != Learner.Stage.ENROLLED:
            raise ValidationError("Credits can only be adjusted for enrolled learners.")

        from timetable.services import _credit_totals

        enrolment = None
        if enrolment_id is not None:
            enrolment = CourseEnrolment.objects.select_for_update().get(pk=enrolment_id, learner=learner)
            if enrolment.course_exit == Learner.Exit.WITHDRAWN:
                raise ValidationError("Cannot adjust credits for a withdrawn course.")
            if not enrolment.is_primary:
                totals = _credit_totals(learner, enrolment=enrolment)
                new_added = int(enrolment.added_credits or 0) + delta
                if new_added < 0:
                    raise ValidationError(
                        f"Cannot deduct below 0 added credits (currently {enrolment.added_credits} added)."
                    )
                if totals["available"] + delta < 0:
                    raise ValidationError(
                        f"Cannot deduct {abs(delta)} credit(s): only {totals['available']} available right now."
                    )
                enrolment.added_credits = new_added
                update_fields = ["added_credits"]
                if delta > 0 and enrolment.course_exit == Learner.Exit.COMPLETED:
                    enrolment.course_exit = ""
                    update_fields.append("course_exit")
                enrolment.save(update_fields=update_fields)
                return learner, _credit_totals(learner, enrolment=enrolment)

        totals = _credit_totals(learner)
        new_added = int(learner.added_credits or 0) + delta
        if new_added < 0:
            raise ValidationError(
                f"Cannot deduct below 0 added credits (currently {learner.added_credits} added)."
            )
        if totals["available"] + delta < 0:
            raise ValidationError(
                f"Cannot deduct {abs(delta)} credit(s): only {totals['available']} available right now."
            )

        learner.added_credits = new_added
        update_fields = ["added_credits"]
        if delta > 0 and learner.course_exit == Learner.Exit.COMPLETED:
            learner.course_exit = ""
            update_fields.append("course_exit")
        learner.save(update_fields=update_fields)
        primary = CourseEnrolment.objects.filter(learner=learner, is_primary=True).first()
        if primary:
            primary.added_credits = learner.added_credits
            primary.course_exit = learner.course_exit
            primary.save(update_fields=["added_credits", "course_exit"])
        updated_totals = _credit_totals(learner)
        return learner, updated_totals


def set_learner_available_credits(
    learner_id: int, target_available: int, *, enrolment_id: int | None = None, actor=None
) -> tuple[Learner, dict, int]:
    """Set a learner's available credit count by computing the safe delta."""
    if not isinstance(target_available, int) or target_available < 0:
        raise ValidationError("Target available credits must be 0 or greater.")
    if target_available > 200:
        raise ValidationError("Target available credits cannot exceed 200.")

    with transaction.atomic():
        learner = Learner.objects.select_for_update().get(pk=learner_id)
        if learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ValidationError("Cannot adjust credits for a withdrawn learner.")
        if learner.stage != Learner.Stage.ENROLLED:
            raise ValidationError("Credits can only be adjusted for enrolled learners.")

        from timetable.services import _credit_totals

        enrolment = None
        if enrolment_id is not None:
            enrolment = CourseEnrolment.objects.get(pk=enrolment_id, learner=learner)
        totals = _credit_totals(learner, enrolment=enrolment if (enrolment and not enrolment.is_primary) else None)
        delta = target_available - totals["available"]
        if delta == 0:
            return learner, totals, 0
        updated_learner, updated_totals = adjust_learner_credits(
            learner.pk, delta, enrolment_id=enrolment_id, actor=actor
        )
        return updated_learner, updated_totals, delta
