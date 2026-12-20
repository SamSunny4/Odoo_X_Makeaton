"""Live course fee, default credit, and per-learner credit control helpers."""

from __future__ import annotations

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import OperationalError, ProgrammingError, transaction
from django.db.models import Count, Q

from core.courses import COURSES
from core.models import Learner

from .models import CourseSetting, SchoolFeeSetting

DEFAULT_EXTRA_LESSON_PAISE = 45000
DEFAULT_FREE_CANCEL_HOURS = 3


def _clear_ai_snapshot() -> None:
    cache.delete("fg_ai_school_snapshot")


def get_courses() -> dict[str, dict]:
    """Return effective course definitions (defaults overlaid with admin DB overrides)."""
    merged = {code: dict(info) for code, info in COURSES.items()}
    try:
        rows = CourseSetting.objects.all()
        for row in rows:
            if row.code in merged:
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
    return merged


def get_course(code: str) -> dict | None:
    return get_courses().get(code)


def get_fee_settings() -> dict:
    try:
        row = SchoolFeeSetting.objects.filter(pk=1).first()
        if row is not None:
            return {
                "extra_lesson_paise": row.extra_lesson_paise,
                "free_cancel_hours": row.free_cancel_hours,
            }
    except (OperationalError, ProgrammingError):
        pass
    return {
        "extra_lesson_paise": DEFAULT_EXTRA_LESSON_PAISE,
        "free_cancel_hours": DEFAULT_FREE_CANCEL_HOURS,
    }


def extra_lesson_paise() -> int:
    return get_fee_settings()["extra_lesson_paise"]


def refresher_lesson_paise() -> int:
    return get_courses()["refresh"]["price_paise"]


def free_cancel_hours() -> int:
    return get_fee_settings()["free_cancel_hours"]


def credit_accounts():
    """Aggregate in one query so the dashboard includes every enrolled learner."""
    from timetable.services import RESERVED_STATUSES, USED_STATUSES

    practice = Q(lessons__purpose="practice")
    return (
        Learner.objects.filter(stage=Learner.Stage.ENROLLED)
        .exclude(course_exit=Learner.Exit.WITHDRAWN)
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


def save_course_settings(rows: list[dict], *, actor=None) -> None:
    """Atomically save validated admin course fee and credit overrides."""
    with transaction.atomic():
        _check_credit_limits({row["code"]: row["included"] for row in rows})
        for row in rows:
            code = row["code"]
            if code not in COURSES:
                raise ValidationError(f"Unknown course code: {code}")
            CourseSetting.objects.update_or_create(
                code=code,
                defaults={
                    "label": row["label"],
                    "included_credits": row["included"],
                    "minutes": row["minutes"],
                    "price_paise": row["price_paise"],
                    "inclusions": row["inclusions"],
                    "updated_by": actor,
                },
            )
    _clear_ai_snapshot()


def save_school_fee_settings(*, extra_paise: int, free_cancel_hours: int, actor=None) -> SchoolFeeSetting:
    with transaction.atomic():
        obj, _ = SchoolFeeSetting.objects.update_or_create(
            pk=1,
            defaults={
                "extra_lesson_paise": extra_paise,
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


def adjust_learner_credits(learner_id: int, delta: int, *, actor=None) -> tuple[Learner, dict]:
    """Safely add or remove practice credits for an enrolled learner."""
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
        updated_totals = _credit_totals(learner)
        return learner, updated_totals


def set_learner_available_credits(learner_id: int, target_available: int, *, actor=None) -> tuple[Learner, dict, int]:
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

        totals = _credit_totals(learner)
        delta = target_available - totals["available"]
        if delta == 0:
            return learner, totals, 0
        updated_learner, updated_totals = adjust_learner_credits(learner.pk, delta, actor=actor)
        return updated_learner, updated_totals, delta
