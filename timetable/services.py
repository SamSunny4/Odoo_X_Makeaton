from datetime import datetime, time, timedelta

from django.core.exceptions import PermissionDenied
from django.db import OperationalError, transaction
from django.db.models import Q
from django.utils import timezone

from core.courses import COURSES
from core.models import Instructor, Learner, Vehicle
from core.roles import role_of

from .models import InstructorLeave, Lesson, VehicleOutage
from .validators import FreeTextError, clean_free_text

SCHOOL_OPEN = time(6, 0)
SCHOOL_CLOSE = time(20, 0)
FREE_CANCEL_MINUTES = 180
ACTIVE_STATUSES = (Lesson.Status.BOOKED, Lesson.Status.NEEDS_RESCHEDULE)
RESERVED_STATUSES = ACTIVE_STATUSES
USED_STATUSES = (Lesson.Status.COMPLETED, Lesson.Status.LATE_CANCELLED)


class ScheduleError(Exception):
    """User-facing refusal for a timetable action."""


class BusyError(ScheduleError):
    """The local SQLite database could not be locked in time."""


def _is_busy_error(exc):
    text = str(exc).lower()
    return "locked" in text or "busy" in text


def _busy_guard(func):
    def wrapped(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except OperationalError as exc:
            if _is_busy_error(exc):
                raise BusyError("The timetable is busy. Please try again.") from exc
            raise

    return wrapped


def _aware(day, clock):
    return timezone.make_aware(datetime.combine(day, clock), timezone.get_current_timezone())


def _local_bounds(day):
    return _aware(day, time.min), _aware(day + timedelta(days=1), time.min)


def _course_for(learner):
    course = COURSES.get(learner.course_code)
    if not course:
        raise ScheduleError("This learner has no valid course for scheduling.")
    return course


def _clean_text(value, *, field_name, max_length, required=True):
    try:
        return clean_free_text(
            value, field_name=field_name, max_length=max_length, required=required
        )
    except FreeTextError as exc:
        raise ScheduleError(str(exc)) from exc


def _credit_totals(learner):
    course = COURSES.get(learner.course_code) or {}
    included = int(course.get("included", 0))
    added = int(learner.added_credits or 0)
    reserved = Lesson.objects.filter(
        learner=learner, status__in=RESERVED_STATUSES
    ).count()
    used = Lesson.objects.filter(learner=learner, status__in=USED_STATUSES).count()
    available = included + added - reserved - used
    return {
        "reserved": reserved,
        "used": used,
        "available": available,
        "unused": available + reserved,
    }


def _vehicle_outage_exists(vehicle, start, end):
    return (
        VehicleOutage.objects.filter(vehicle=vehicle, starts_at__lt=end)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=start))
        .exists()
    )


def _validate_slot(
    learner,
    instructor,
    vehicle,
    start,
    end,
    *,
    now,
    exclude_lesson_id=None,
    require_credit=False,
):
    course = _course_for(learner)
    if learner.stage != Learner.Stage.ENROLLED:
        raise ScheduleError("Only enrolled learners can be scheduled.")
    if vehicle.kind != course["kind"]:
        raise ScheduleError("Choose a vehicle that matches the learner's course.")

    local_start = timezone.localtime(start)
    local_end = timezone.localtime(end)
    if local_start.date() != local_end.date():
        raise ScheduleError("A lesson must fit inside one local day.")
    if local_start.time() < SCHOOL_OPEN or local_end.time() > SCHOOL_CLOSE:
        raise ScheduleError("The lesson must fit inside school hours, 06:00 to 20:00.")
    if (
        local_start.time() < instructor.shift_start
        or local_end.time() > instructor.shift_end
    ):
        raise ScheduleError("The lesson must fit inside the instructor's shift.")
    if start <= now:
        raise ScheduleError("A lesson must start in the future.")

    day = local_start.date()
    if InstructorLeave.objects.filter(instructor=instructor, date=day).exists():
        raise ScheduleError("The instructor is on leave for that day.")
    if _vehicle_outage_exists(vehicle, start, end):
        raise ScheduleError("That vehicle is out of service for that time.")

    active = Lesson.objects.filter(
        status__in=ACTIVE_STATUSES, start__lt=end, end__gt=start
    )
    if exclude_lesson_id is not None:
        active = active.exclude(pk=exclude_lesson_id)
    if active.filter(learner=learner).exists():
        raise ScheduleError("The learner already has a lesson in that slot.")
    if active.filter(instructor=instructor).exists():
        raise ScheduleError("The instructor is already booked in that slot.")
    if active.filter(vehicle=vehicle).exists():
        raise ScheduleError("The vehicle is already booked in that slot.")

    if require_credit and _credit_totals(learner)["available"] <= 0:
        raise ScheduleError(
            "No lesson credit is available for this learner. Ask the office to add one."
        )


@_busy_guard
def create_lesson(*, learner_id, instructor_id, vehicle_id, date, start_time, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        try:
            learner = Learner.objects.get(pk=learner_id)
            instructor = Instructor.objects.get(pk=instructor_id)
            vehicle = Vehicle.objects.get(pk=vehicle_id)
        except (Learner.DoesNotExist, Instructor.DoesNotExist, Vehicle.DoesNotExist):
            raise ScheduleError("Select valid lesson details.")
        course = _course_for(learner)
        start = _aware(date, start_time)
        end = start + timedelta(minutes=course["minutes"])
        _validate_slot(
            learner,
            instructor,
            vehicle,
            start,
            end,
            now=now,
            require_credit=True,
        )
        return Lesson.objects.create(
            learner=learner,
            instructor=instructor,
            vehicle=vehicle,
            start=start,
            end=end,
            status=Lesson.Status.BOOKED,
        )


@_busy_guard
def move_lesson(
    *, lesson_id, instructor_id, vehicle_id, date, start_time, now=None
):
    now = now or timezone.now()
    with transaction.atomic():
        try:
            lesson = (
                Lesson.objects.select_for_update()
                .select_related("learner")
                .get(pk=lesson_id)
            )
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        if lesson.status != Lesson.Status.BOOKED:
            raise ScheduleError("Only a booked lesson can be moved.")
        try:
            instructor = Instructor.objects.get(pk=instructor_id)
            vehicle = Vehicle.objects.get(pk=vehicle_id)
        except (Instructor.DoesNotExist, Vehicle.DoesNotExist):
            raise ScheduleError("Select a valid instructor and vehicle.")
        course = _course_for(lesson.learner)
        start = _aware(date, start_time)
        end = start + timedelta(minutes=course["minutes"])
        _validate_slot(
            lesson.learner,
            instructor,
            vehicle,
            start,
            end,
            now=now,
            exclude_lesson_id=lesson.pk,
            require_credit=False,
        )
        lesson.instructor = instructor
        lesson.vehicle = vehicle
        lesson.start = start
        lesson.end = end
        lesson.save()
        return lesson


@_busy_guard
def resolve_disruption(*, lesson_id, vehicle_id=None, instructor_id=None, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        try:
            lesson = (
                Lesson.objects.select_for_update()
                .select_related("learner", "instructor", "vehicle")
                .get(pk=lesson_id)
            )
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        if lesson.status != Lesson.Status.NEEDS_RESCHEDULE:
            raise ScheduleError(
                "This lesson is no longer waiting for reassignment. Reload the timetable."
            )
        try:
            vehicle = (
                Vehicle.objects.get(pk=vehicle_id) if vehicle_id else lesson.vehicle
            )
            instructor = (
                Instructor.objects.get(pk=instructor_id)
                if instructor_id
                else lesson.instructor
            )
        except (Vehicle.DoesNotExist, Instructor.DoesNotExist):
            raise ScheduleError("Select a valid replacement vehicle and instructor.")
        _validate_slot(
            lesson.learner,
            instructor,
            vehicle,
            lesson.start,
            lesson.end,
            now=now,
            exclude_lesson_id=lesson.pk,
            require_credit=False,
        )
        lesson.vehicle = vehicle
        lesson.instructor = instructor
        lesson.status = Lesson.Status.BOOKED
        lesson.save()
        return lesson


@_busy_guard
def cancel_lesson(*, lesson_id, school=False, reason="", now=None):
    now = now or timezone.now()
    with transaction.atomic():
        try:
            lesson = Lesson.objects.select_for_update().get(pk=lesson_id)
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        if school:
            if lesson.status not in ACTIVE_STATUSES:
                raise ScheduleError("Only an active lesson can be released for school reasons.")
            text = _clean_text(
                reason or "Released by the school",
                field_name="reason",
                max_length=200,
                required=True,
            )
            lesson.status = Lesson.Status.CANCELLED
            lesson.disruption_reason = text
            lesson.save()
            return lesson
        if lesson.status != Lesson.Status.BOOKED:
            raise ScheduleError("Only a booked lesson can be cancelled.")
        if now >= lesson.start:
            raise ScheduleError("A lesson that has already started cannot be cancelled.")
        free_at = lesson.start - timedelta(minutes=FREE_CANCEL_MINUTES)
        lesson.status = (
            Lesson.Status.CANCELLED
            if now <= free_at
            else Lesson.Status.LATE_CANCELLED
        )
        lesson.save()
        return lesson


@_busy_guard
def complete_lesson(*, lesson_id, user, skill, rating, note, now=None):
    now = now or timezone.now()
    if role_of(user) != "instructor":
        raise PermissionDenied
    clean_skill = _clean_text(skill, field_name="skill", max_length=100)
    clean_note = _clean_text(note, field_name="note", max_length=400)
    try:
        if isinstance(rating, bool):
            raise ValueError
        rating_value = int(rating)
    except (TypeError, ValueError):
        raise ScheduleError("Choose a rating from 1 to 5.")
    if not 1 <= rating_value <= 5:
        raise ScheduleError("Choose a rating from 1 to 5.")
    with transaction.atomic():
        try:
            lesson = (
                Lesson.objects.select_for_update()
                .select_related("instructor")
                .get(pk=lesson_id)
            )
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        instructor = Instructor.objects.filter(user=user).first()
        if instructor is None or lesson.instructor_id != instructor.pk:
            raise PermissionDenied
        if lesson.status != Lesson.Status.BOOKED:
            raise ScheduleError("Only a booked lesson can be completed once.")
        if now < lesson.end:
            raise ScheduleError("This lesson has not ended yet.")
        lesson.skill = clean_skill
        lesson.rating = rating_value
        lesson.note = clean_note
        lesson.status = Lesson.Status.COMPLETED
        lesson.completed_at = now
        lesson.save()
        return lesson


def _record_outage(*, vehicle, reason, reported_by, ends_at, now):
    if ends_at is not None:
        if timezone.is_naive(ends_at):
            ends_at = timezone.make_aware(ends_at, timezone.get_current_timezone())
        if ends_at <= now:
            raise ScheduleError("The closing time must be after the opening time.")
    clean_reason = _clean_text(
        reason or "Vehicle unavailable", field_name="reason", max_length=160
    )
    existing = (
        VehicleOutage.objects.select_for_update()
        .filter(vehicle=vehicle, starts_at__lte=now)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
        .order_by("starts_at", "pk")
        .first()
    )
    if existing is not None:
        outage = existing
        created = False
        clean_reason = existing.reason or clean_reason
        if outage.ends_at is None and ends_at is not None:
            outage.ends_at = ends_at
            outage.save(update_fields=["ends_at"])
    else:
        outage = VehicleOutage.objects.create(
            vehicle=vehicle,
            starts_at=now,
            ends_at=ends_at,
            reason=clean_reason,
            reported_by=reported_by,
        )
        created = True

    disruption = f"{vehicle.code} unavailable: {clean_reason}"[:200]
    affected = Lesson.objects.select_for_update().filter(
        vehicle=vehicle, status=Lesson.Status.BOOKED, end__gt=now
    )
    if outage.ends_at is not None:
        affected = affected.filter(start__lt=outage.ends_at)
    affected_ids = list(affected.values_list("pk", flat=True))
    if affected_ids:
        Lesson.objects.filter(pk__in=affected_ids).update(
            status=Lesson.Status.NEEDS_RESCHEDULE, disruption_reason=disruption
        )
    impacted = list(
        Lesson.objects.filter(pk__in=affected_ids)
        .select_related("learner", "instructor", "vehicle")
        .order_by("start", "pk")
    )
    return outage, created, impacted


@_busy_guard
def report_breakdown(*, user, lesson_id, reason="", now=None):
    now = now or timezone.now()
    if role_of(user) != "instructor":
        raise PermissionDenied
    with transaction.atomic():
        try:
            lesson = (
                Lesson.objects.select_for_update()
                .select_related("instructor", "vehicle")
                .get(pk=lesson_id)
            )
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        instructor = Instructor.objects.filter(user=user).first()
        if instructor is None or lesson.instructor_id != instructor.pk:
            raise PermissionDenied
        if lesson.status not in ACTIVE_STATUSES:
            raise ScheduleError("Only an active lesson can report a breakdown.")
        if lesson.end <= now:
            raise ScheduleError("Only an upcoming or active lesson can report a breakdown.")
        return _record_outage(
            vehicle=lesson.vehicle,
            reason=reason or "Breakdown reported",
            reported_by=user,
            ends_at=None,
            now=now,
        )


@_busy_guard
def mark_vehicle_unavailable(
    *, vehicle_id, ends_at=None, reason="", reported_by=None, now=None
):
    now = now or timezone.now()
    with transaction.atomic():
        try:
            vehicle = Vehicle.objects.get(pk=vehicle_id)
        except Vehicle.DoesNotExist:
            raise ScheduleError("Select a valid vehicle.")
        if reported_by is not None and not reported_by.is_authenticated:
            reported_by = None
        return _record_outage(
            vehicle=vehicle,
            reason=reason or "Marked unavailable by the office",
            reported_by=reported_by,
            ends_at=ends_at,
            now=now,
        )


@_busy_guard
def close_outage(*, outage_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        try:
            outage = VehicleOutage.objects.select_for_update().get(pk=outage_id)
        except VehicleOutage.DoesNotExist:
            raise ScheduleError("Outage not found.")
        if outage.ends_at is not None:
            raise ScheduleError("This outage is already closed.")
        if now <= outage.starts_at:
            raise ScheduleError("The outage cannot close before it opens.")
        outage.ends_at = now
        outage.save()
        return outage


@_busy_guard
def mark_instructor_leave(*, instructor_id, date, reason="", now=None):
    now = now or timezone.now()
    with transaction.atomic():
        try:
            instructor = Instructor.objects.get(pk=instructor_id)
        except Instructor.DoesNotExist:
            raise ScheduleError("Select a valid instructor.")
        clean_reason = _clean_text(
            reason or "Instructor leave", field_name="reason", max_length=200
        )
        leave, created = InstructorLeave.objects.get_or_create(
            instructor=instructor,
            date=date,
            defaults={"reason": clean_reason},
        )
        day_start, day_end = _local_bounds(date)
        affected_ids = list(
            Lesson.objects.select_for_update()
            .filter(
                instructor=instructor,
                status=Lesson.Status.BOOKED,
                start__gte=day_start,
                start__lt=day_end,
                end__gt=now,
            )
            .values_list("pk", flat=True)
        )
        if affected_ids:
            Lesson.objects.filter(pk__in=affected_ids).update(
                status=Lesson.Status.NEEDS_RESCHEDULE,
                disruption_reason=f"Instructor {instructor.code} on leave",
            )
        impacted = list(
            Lesson.objects.filter(pk__in=affected_ids)
            .select_related("learner", "instructor", "vehicle")
            .order_by("start", "pk")
        )
        return leave, created, impacted


def _vehicle_day_minutes(vehicle, lesson_start):
    local_day = timezone.localtime(lesson_start).date()
    day_start, day_end = _local_bounds(local_day)
    lessons = Lesson.objects.filter(
        vehicle=vehicle,
        start__gte=day_start,
        start__lt=day_end,
        status__in=(Lesson.Status.BOOKED, Lesson.Status.COMPLETED),
    )
    return sum(
        int((lesson.end - lesson.start).total_seconds() // 60) for lesson in lessons
    )


def suggest_vehicles_for_lesson(lesson):
    from .fleet import REPEATED_OUTAGE_DAYS, rank_vehicles_for_equalisation

    course = COURSES.get(lesson.learner.course_code)
    if not course:
        return []
    local_day = timezone.localtime(lesson.start).date()
    now = timezone.now()
    since = now - timedelta(days=REPEATED_OUTAGE_DAYS)
    recent_counts = {}
    for vehicle_id in VehicleOutage.objects.filter(starts_at__gte=since).values_list(
        "vehicle_id", flat=True
    ):
        recent_counts[vehicle_id] = recent_counts.get(vehicle_id, 0) + 1

    candidates = []
    for vehicle in (
        Vehicle.objects.filter(kind=course["kind"])
        .select_related("profile")
        .order_by("code")
    ):
        profile = getattr(vehicle, "profile", None)
        if profile is not None and not profile.active:
            continue
        if _vehicle_outage_exists(vehicle, lesson.start, lesson.end):
            continue
        conflict = (
            Lesson.objects.filter(
                status__in=ACTIVE_STATUSES,
                vehicle=vehicle,
                start__lt=lesson.end,
                end__gt=lesson.start,
            )
            .exclude(pk=lesson.pk)
            .exists()
        )
        if conflict:
            continue
        candidates.append(
            {
                "vehicle": vehicle,
                "profile": profile,
                "minutes": _vehicle_day_minutes(vehicle, lesson.start),
                "recent_outages": recent_counts.get(vehicle.pk, 0),
            }
        )
    return rank_vehicles_for_equalisation(candidates, today=local_day)


def _lesson_display(lesson):
    local = timezone.localtime(lesson.start)
    return (
        f"{local:%a %d %b, %H:%M} · {lesson.learner.name} · "
        f"{lesson.vehicle.code} · {lesson.instructor.code}"
    )


def summary(user):
    result = {
        "next_lesson": "",
        "available": None,
        "reserved": None,
        "used": None,
        "unresolved": 0,
    }
    role = role_of(user)
    if role is None:
        return result
    if role == "learner":
        learner = Learner.objects.filter(user=user).first()
        if learner is None:
            return result
        totals = _credit_totals(learner)
        result.update(
            available=totals["available"],
            reserved=totals["reserved"],
            used=totals["used"],
        )
        lessons = Lesson.objects.filter(learner=learner)
    elif role == "instructor":
        instructor = Instructor.objects.filter(user=user).first()
        if instructor is None:
            return result
        lessons = Lesson.objects.filter(instructor=instructor)
    else:
        lessons = Lesson.objects.all()
    result["unresolved"] = lessons.filter(
        status=Lesson.Status.NEEDS_RESCHEDULE
    ).count()
    upcoming = (
        lessons.filter(status=Lesson.Status.BOOKED, start__gt=timezone.now())
        .select_related("learner", "instructor", "vehicle")
        .order_by("start", "pk")
        .first()
    )
    if upcoming is not None:
        result["next_lesson"] = _lesson_display(upcoming)
    return result
