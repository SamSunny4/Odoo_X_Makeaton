from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from django.core.exceptions import PermissionDenied
from django.db import OperationalError, transaction
from django.db.models import Q
from django.utils import timezone

from core.courses import COURSES
from core.models import CourseEnrolment, Instructor, Learner, Vehicle
from core.roles import role_of
from office.pricing import free_cancel_hours, get_course

from . import weather
from .models import (
    ALL_CHECK_FIELDS,
    InstructorBlock,
    InstructorLeave,
    LeaveRequest,
    Lesson,
    TestChecklist,
    TrainingDraft,
    VehicleIssue,
    VehicleOutage,
    VehicleProfile,
)
from .validators import FreeTextError, clean_free_text

SCHOOL_OPEN = time(6, 0)
SCHOOL_CLOSE = time(20, 0)
ACTIVE_STATUSES = (Lesson.Status.BOOKED, Lesson.Status.NEEDS_RESCHEDULE)
RESERVED_STATUSES = ACTIVE_STATUSES
USED_STATUSES = (Lesson.Status.COMPLETED, Lesson.Status.LATE_CANCELLED, Lesson.Status.NO_SHOW)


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


def resolve_enrolment(learner, *, enrolment=None, enrolment_id=None, course_code=None):
    """Resolve an optional enrolment/course_code on a learner; returns (enrolment_or_None, code, is_primary)."""
    if enrolment is None and enrolment_id is not None:
        enrolment = CourseEnrolment.objects.filter(pk=enrolment_id, learner=learner).first()
        if enrolment is None:
            raise ScheduleError("Selected course enrolment was not found for this learner.")
    if enrolment is not None:
        if course_code and course_code != enrolment.course_code:
            raise ScheduleError("The course does not match this enrolment.")
        if enrolment.learner_id != learner.pk:
            raise ScheduleError("Selected course enrolment does not belong to this learner.")
        return enrolment, enrolment.course_code, bool(enrolment.is_primary)
    if course_code:
        if course_code == learner.course_code:
            primary = CourseEnrolment.objects.filter(learner=learner, is_primary=True).first()
            return primary, learner.course_code, True
        found = CourseEnrolment.objects.filter(learner=learner, course_code=course_code).first()
        if found is None:
            raise ScheduleError("This learner is not enrolled in the selected course.")
        return found, found.course_code, bool(found.is_primary)
    primary = CourseEnrolment.objects.filter(learner=learner, is_primary=True).first()
    return primary, learner.course_code, True


def _course_for(learner, enrolment=None):
    code = enrolment.course_code if enrolment is not None and not enrolment.is_primary else learner.course_code
    course = get_course(code)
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


def _credit_totals(learner, enrolment=None):
    if enrolment is not None and not enrolment.is_primary:
        course = get_course(enrolment.course_code) or {}
        included = int(course.get("included", 0))
        added = int(enrolment.added_credits or 0)
        reserved = Lesson.objects.filter(
            learner=learner, enrolment=enrolment, purpose="practice", status__in=RESERVED_STATUSES
        ).count()
        used = Lesson.objects.filter(
            learner=learner, enrolment=enrolment, purpose="practice", status__in=USED_STATUSES
        ).count()
        available = included + added - reserved - used
        return {
            "reserved": reserved,
            "used": used,
            "available": available,
            "unused": available + reserved,
        }
    course = get_course(learner.course_code) or {}
    included = int(course.get("included", 0))
    added = int(learner.added_credits or 0)
    primary_q = Q(enrolment__isnull=True) | Q(enrolment__is_primary=True)
    reserved = Lesson.objects.filter(
        primary_q, learner=learner, purpose="practice", status__in=RESERVED_STATUSES
    ).count()
    used = Lesson.objects.filter(
        primary_q, learner=learner, purpose="practice", status__in=USED_STATUSES
    ).count()
    available = included + added - reserved - used
    return {
        "reserved": reserved,
        "used": used,
        "available": available,
        "unused": available + reserved,
    }


def _finish_practice_course(lesson):
    if lesson.purpose != Lesson.Purpose.PRACTICE:
        return
    learner = Learner.objects.select_for_update().get(pk=lesson.learner_id)
    enrolment = (
        CourseEnrolment.objects.select_for_update().filter(pk=lesson.enrolment_id).first()
        if lesson.enrolment_id
        else None
    )
    if enrolment is not None and not enrolment.is_primary:
        if enrolment.course_code != "plus" and not enrolment.course_exit and _credit_totals(learner, enrolment=enrolment)["unused"] <= 0:
            from office.services import close_single_course_enrolment
            close_single_course_enrolment(learner.pk, enrolment.pk, Learner.Exit.COMPLETED)
        return
    # The licence package still needs its test, even after all practice credits are used.
    if learner.course_code != "plus" and not learner.course_exit and _credit_totals(learner)["unused"] <= 0:
        other_active = CourseEnrolment.objects.filter(learner=learner, is_primary=False, course_exit="").exists()
        if enrolment is not None:
            enrolment.course_exit = Learner.Exit.COMPLETED
            enrolment.save(update_fields=["course_exit"])
        if other_active:
            learner.course_exit = Learner.Exit.COMPLETED
            learner.save(update_fields=["course_exit"])
        else:
            from academy.portraits import end_course
            from .models import WaitEntry
            end_course(learner.pk, Learner.Exit.COMPLETED)
            WaitEntry.objects.filter(learner=learner).delete()


def credit_breakdown(learner, totals=None, completed=None):
    """Distinguish instruction received from chargeable late cancellations."""
    if totals is None:
        totals = _credit_totals(learner)
    if any(totals.get(key) is None for key in ("available", "used", "reserved")):
        return None
    total = totals["available"] + totals["used"] + totals["reserved"]
    if completed is None:
        completed = Lesson.objects.filter(
            learner=learner, purpose="practice", status=Lesson.Status.COMPLETED
        ).count()
    return {
        **totals, "total": total, "completed": completed,
        "late": max(0, totals["used"] - completed),
        "percent": round(100 * completed / total) if total else None,
    }


def _vehicle_outage_exists(vehicle, start, end):
    return (
        VehicleOutage.objects.filter(vehicle=vehicle, starts_at__lt=end)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=start))
        .exists()
    )


def instructor_block_exists(instructor, start, end):
    return (
        InstructorBlock.objects.filter(instructor=instructor, starts_at__lt=end)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=start))
        .exists()
    )


def instructor_has_login(instructor):
    user = getattr(instructor, "user", None)
    return bool(user and user.is_active and user.has_usable_password())


def vehicle_issue(vehicle, day):
    profile = getattr(vehicle, "profile", None)
    if not profile or not profile.active:
        return "Vehicle is inactive or missing its profile."
    if vehicle.kind == Vehicle.Kind.CAR and not profile.dual_control_fitted:
        return "Training cars must have dual controls."
    if not profile.insurance_valid_until:
        return "Enter the vehicle insurance expiry date first."
    for field, label in (("insurance", "Insurance"), ("puc", "PUC"),
                         ("fitness", "Fitness"), ("road_tax", "Road tax")):
        expiry = getattr(profile, field + "_valid_until")
        if expiry and expiry < day:
            return f"{label} expired before the lesson date."
    return None


def instructor_choices(learner, *, course_code=None):
    code = course_code or learner.course_code
    kind = COURSES[code]["kind"]
    today = timezone.localdate()
    return [coach for coach in Instructor.objects.select_related("profile", "user").order_by("name", "code")
            if not instructor_issue(coach, kind, today, require_login=True)]


def instructor_issue(instructor, kind, day, *, require_login=False):
    profile = getattr(instructor, "profile", None)
    if not profile or not profile.active:
        return "Instructor is inactive or missing a profile."
    if not (profile.teaches_car if kind == "car" else profile.teaches_scooter):
        return f"This instructor does not teach {kind} lessons."
    expiry = profile.instructor_licence_valid_until
    if not profile.instructor_licence_seen or not expiry or expiry < day:
        return "Instructor licence is unverified or expired for that date."
    if require_login and not instructor_has_login(instructor):
        return "Instructor does not have an active portal login."
    return None


def sync_test(learner, day):
    record = learner.licence_record
    record.test_date = day
    record.test_result = "pending"
    record.save(update_fields=["test_date", "test_result"])


def check_test_date(learner, day, *, course_code=None):
    from office.services import licence_status
    record = getattr(learner, "licence_record", None)
    status = licence_status(record)
    has_plus = (course_code or learner.course_code) == "plus" and (
        (learner.course_code == "plus" and not learner.course_exit)
        or CourseEnrolment.objects.filter(
            learner=learner, course_code="plus", is_primary=False, course_exit=""
        ).exists()
    )
    if not has_plus or status["pending"] or record.test_result == "pass":
        raise ScheduleError("Test cars require Car + Licence and a current learner licence record.")
    if not status["earliest_test_date"] <= day <= status["expiry_date"]:
        raise ScheduleError("Choose a test date within the eligible licence window.")


def _assert_version(lesson, expected_version):
    if expected_version is None:
        return
    if not expected_version or lesson.updated_at.isoformat() != expected_version:
        raise ScheduleError("This lesson changed in another tab. Refresh the timetable and try again.")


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
    purpose="practice",
    require_login=False,
    enrolment=None,
):
    course = _course_for(learner, enrolment=enrolment)
    enrolment_exit = (
        enrolment.course_exit
        if (enrolment is not None and not enrolment.is_primary)
        else learner.course_exit
    )
    if learner.course_exit == Learner.Exit.WITHDRAWN or enrolment_exit == Learner.Exit.WITHDRAWN:
        raise ScheduleError("This learner has withdrawn.")
    if enrolment_exit == Learner.Exit.COMPLETED and purpose == "practice":
        raise ScheduleError("This course is closed. Add an extra lesson or reopen before booking.")
    if purpose == "trial":
        if learner.stage not in ("trial", "enrolled") or (not exclude_lesson_id and learner.stage != "trial"):
            raise ScheduleError("Mark the trial request before booking.")
    elif learner.stage != Learner.Stage.ENROLLED:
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
    issue = vehicle_issue(vehicle, day) or instructor_issue(instructor, vehicle.kind, day, require_login=require_login)
    if issue:
        raise ScheduleError(issue)
    if InstructorLeave.objects.filter(instructor=instructor, date=day).exists():
        raise ScheduleError("The instructor is on leave for that day.")
    if instructor_block_exists(instructor, start - timedelta(minutes=learner.pickup_minutes), end):
        raise ScheduleError("The instructor is marked unavailable for that time.")
    if _vehicle_outage_exists(vehicle, start - timedelta(minutes=learner.pickup_minutes), end):
        raise ScheduleError("That vehicle is out of service for that time.")

    active = Lesson.objects.filter(
        status__in=ACTIVE_STATUSES
    ).filter(
        Q(start__lt=end, end__gt=start)
        | Q(change_pending=True, proposed_start__lt=end, proposed_end__gt=start)
    )
    if exclude_lesson_id is not None:
        active = active.exclude(pk=exclude_lesson_id)
    if active.filter(learner=learner).exists():
        raise ScheduleError("The learner already has a lesson in that slot.")
    if active.filter(Q(instructor=instructor) | Q(change_pending=True, proposed_instructor=instructor)).exists():
        raise ScheduleError("The instructor is already booked in that slot.")
    if active.filter(Q(vehicle=vehicle) | Q(change_pending=True, proposed_vehicle=vehicle)).exists():
        raise ScheduleError("The vehicle is already booked in that slot.")

    if purpose == "test":
        check_test_date(learner, day, course_code=enrolment.course_code if enrolment and not enrolment.is_primary else None)
    if purpose != "practice" and Lesson.objects.filter(
        learner=learner, purpose=purpose, status__in=ACTIVE_STATUSES
    ).exclude(pk=exclude_lesson_id).exists():
        raise ScheduleError("There is already an active reservation of this type.")
    pickup = learner.pickup_minutes
    if pickup and (start - timedelta(minutes=pickup) < _aware(day, instructor.shift_start)):
        raise ScheduleError("Pickup would begin before the shift.")
    nearby = Lesson.objects.filter(
        Q(learner=learner)
        | Q(instructor=instructor)
        | Q(vehicle=vehicle)
        | Q(change_pending=True, proposed_instructor=instructor)
        | Q(change_pending=True, proposed_vehicle=vehicle),
        status__in=ACTIVE_STATUSES,
    ).filter(
        Q(start__lt=end + timedelta(minutes=60), end__gt=start - timedelta(minutes=pickup))
        | Q(
            change_pending=True,
            proposed_start__lt=end + timedelta(minutes=60),
            proposed_end__gt=start - timedelta(minutes=pickup),
        )
    ).exclude(pk=exclude_lesson_id).select_related("learner")
    for row in nearby:
        row_pickup = row.learner.pickup_minutes
        if row.start - timedelta(minutes=row_pickup) < end and row.end > start - timedelta(minutes=pickup):
            if row.learner_id == learner.pk or row.instructor_id == instructor.pk or row.vehicle_id == vehicle.pk:
                raise ScheduleError("Allow enough time for pickup between lessons.")
        if row.has_proposal and (
            row.proposed_start - timedelta(minutes=row_pickup) < end
            and row.proposed_end > start - timedelta(minutes=pickup)
        ):
            if (
                row.learner_id == learner.pk
                or row.proposed_instructor_id == instructor.pk
                or row.proposed_vehicle_id == vehicle.pk
            ):
                raise ScheduleError("Allow enough time for pickup around a pending move proposal.")
    if require_credit and _credit_totals(learner, enrolment=enrolment)["available"] <= 0:
        raise ScheduleError(
            "No lesson credit is available for this learner. Ask the office to add one."
        )


@_busy_guard
def create_lesson(
    *, learner_id, instructor_id, vehicle_id, date, start_time, now=None,
    purpose="practice", require_login=False, enrolment_id=None, course_code=None,
):
    if purpose not in Lesson.Purpose.values:
        raise ScheduleError("Invalid booking type.")
    now = now or timezone.now()
    with transaction.atomic():
        try:
            learner = Learner.objects.get(pk=learner_id)
            instructor = Instructor.objects.select_related("profile", "user").get(pk=instructor_id)
            vehicle = Vehicle.objects.get(pk=vehicle_id)
        except (Learner.DoesNotExist, Instructor.DoesNotExist, Vehicle.DoesNotExist):
            raise ScheduleError("Select valid lesson details.")
        if purpose == "test" and enrolment_id is None and not course_code:
            course_code = "plus"
        enrolment, _code, _is_primary = resolve_enrolment(
            learner, enrolment_id=enrolment_id, course_code=course_code
        )
        course = _course_for(learner, enrolment=enrolment)
        if enrolment_id is None and not course_code and (
            vehicle.kind != course["kind"] or learner.course_exit == Learner.Exit.COMPLETED
        ):
            matching_enr = next(
                (
                    e for e in CourseEnrolment.objects.filter(learner=learner, is_primary=False, course_exit="").order_by("enrolled_at", "pk")
                    if (get_course(e.course_code) or {}).get("kind") == vehicle.kind
                ),
                None,
            )
            if matching_enr is not None:
                enrolment = matching_enr
                course = _course_for(learner, enrolment=enrolment)
        start = _aware(date, start_time)
        end = start + timedelta(minutes=course["minutes"])
        _validate_slot(
            learner,
            instructor,
            vehicle,
            start,
            end,
            now=now,
            require_credit=purpose == "practice", purpose=purpose,
            require_login=require_login,
            enrolment=enrolment,
        )
        if purpose == "test":
            sync_test(learner, date)
        return Lesson.objects.create(
            purpose=purpose,
            learner=learner,
            enrolment=enrolment,
            instructor=instructor,
            vehicle=vehicle,
            start=start,
            end=end,
            status=Lesson.Status.BOOKED,
        )


@_busy_guard
def move_lesson(
    *, lesson_id, instructor_id, vehicle_id, date, start_time, now=None, actor=None, propose=False,
    confirmed=False, expected_version=None, require_login=False,
):
    if confirmed and actor is not None and role_of(actor) != "admin":
        raise PermissionDenied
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
        _assert_version(lesson, expected_version)
        if lesson.status != Lesson.Status.BOOKED:
            raise ScheduleError("Only a booked lesson can be moved.")
        if lesson.start <= now:
            raise ScheduleError("A started lesson cannot be moved. Record its outcome instead.")
        try:
            instructor = Instructor.objects.select_related("profile", "user").get(pk=instructor_id)
            vehicle = Vehicle.objects.get(pk=vehicle_id)
        except (Instructor.DoesNotExist, Vehicle.DoesNotExist):
            raise ScheduleError("Select a valid instructor and vehicle.")
        course = _course_for(lesson.learner, enrolment=lesson.enrolment)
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
            require_credit=False, purpose=lesson.purpose,
            require_login=require_login,
            enrolment=lesson.enrolment,
        )
        from . import recovery
        before = recovery.snapshot(lesson)
        if propose:
            # Keep the original confirmed slot intact until the learner accepts the proposed move.
            lesson.change_pending = True
            lesson.proposed_start = start
            lesson.proposed_end = end
            lesson.proposed_instructor = instructor
            lesson.proposed_vehicle = vehicle
            lesson.recovery_due = min(
                recovery.deadline_for(start, lesson.learner.pickup_minutes, now),
                recovery.deadline_for(lesson.start, lesson.learner.pickup_minutes, now),
            )
            lesson.save()
            recovery.log(lesson, "Move proposed", actor, before)
            return lesson

        vacated = None
        if lesson.purpose == "practice" and lesson.start > now and (
            lesson.start != start or lesson.vehicle_id != vehicle.pk or lesson.instructor_id != instructor.pk
        ):
            vacated = {
                "purpose": lesson.purpose,
                "start": lesson.start,
                "end": lesson.end,
                "vehicle": lesson.vehicle,
                "learner_id": lesson.learner_id,
            }
        lesson.change_pending = not confirmed
        lesson.instructor = instructor
        lesson.vehicle = vehicle
        lesson.start = start
        lesson.end = end
        lesson.proposed_start = None
        lesson.proposed_end = None
        lesson.proposed_instructor = None
        lesson.proposed_vehicle = None
        lesson.recovery_due = None if confirmed else recovery.deadline(lesson, now)
        lesson.save()
        if lesson.purpose == "test":
            sync_test(lesson.learner, date)
        recovery.log(lesson, "Lesson moved by office (confirmed)" if confirmed else "Lesson moved", actor, before)
        if vacated:
            recovery.fill_vacancy(vacated, now)
        return lesson


@_busy_guard
def resolve_disruption(*, lesson_id, vehicle_id=None, instructor_id=None,
                       date=None, start_time=None, now=None, actor=None,
                       expected_version=None, require_login=False):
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
        _assert_version(lesson, expected_version)
        if lesson.recovery_due and lesson.recovery_due <= now and lesson.status == Lesson.Status.NEEDS_RESCHEDULE:
            raise ScheduleError("The recovery window closed. Release this lesson without charge.")
        if lesson.status != Lesson.Status.NEEDS_RESCHEDULE:
            raise ScheduleError(
                "This lesson is no longer waiting for reassignment. Reload the timetable."
            )
        try:
            vehicle = (
                Vehicle.objects.get(pk=vehicle_id) if vehicle_id else lesson.vehicle
            )
            instructor = (
                Instructor.objects.select_related("profile", "user").get(pk=instructor_id)
                if instructor_id
                else Instructor.objects.select_related("profile", "user").get(pk=lesson.instructor_id)
            )
        except (Vehicle.DoesNotExist, Instructor.DoesNotExist):
            raise ScheduleError("Select a valid replacement vehicle and instructor.")
        from . import recovery
        before = recovery.snapshot(lesson)
        if (date is None) != (start_time is None):
            raise ScheduleError("Choose both a new date and time.")
        if date is not None:
            lesson.start = _aware(date, start_time)
            lesson.end = lesson.start + timedelta(minutes=_course_for(lesson.learner, enrolment=lesson.enrolment)["minutes"])
        _validate_slot(
            lesson.learner,
            instructor,
            vehicle,
            lesson.start,
            lesson.end,
            now=now,
            exclude_lesson_id=lesson.pk,
            require_credit=False, purpose=lesson.purpose,
            require_login=require_login,
            enrolment=lesson.enrolment,
        )
        lesson.vehicle = vehicle
        lesson.instructor = instructor
        lesson.status = Lesson.Status.BOOKED
        lesson.proposed_start = None
        lesson.proposed_end = None
        lesson.proposed_instructor = None
        lesson.proposed_vehicle = None
        lesson.disruption_reason = ""
        lesson.change_pending = True
        lesson.recovery_due = recovery.deadline(lesson, now)
        lesson.save()
        recovery.log(lesson, "Replacement offered", actor, before)
        return lesson


@_busy_guard
def cancel_lesson(*, lesson_id, school=False, reason="", now=None, actor=None, expected_version=None, cancel_booking=False):
    from . import recovery
    now = now or timezone.now()
    with transaction.atomic():
        try:
            lesson = Lesson.objects.select_for_update().get(pk=lesson_id)
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        _assert_version(lesson, expected_version)
        if not school and lesson.status == "booked" and lesson.start > now:
            weather.apply_forecast([lesson], now)
            if lesson.weather_hold:
                school = True
                reason = "Weather hold"
        # Withdrawing a pending proposal keeps the original confirmed booking intact.
        if lesson.has_proposal and lesson.status == "booked" and not (school and cancel_booking):
            if school or lesson.change_pending:
                lesson.change_pending = False
                lesson.proposed_start = None
                lesson.proposed_end = None
                lesson.proposed_instructor = None
                lesson.proposed_vehicle = None
                lesson.recovery_due = None
                lesson.save()
                recovery.log(lesson, (reason or "Offer withdrawn")[:80], actor)
                return lesson
        if lesson.change_pending and lesson.status == "booked":
            school = True
            reason = reason or "Offer withdrawn"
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
            lesson.change_pending = False
            lesson.proposed_start = None
            lesson.proposed_end = None
            lesson.proposed_instructor = None
            lesson.proposed_vehicle = None
            lesson.recovery_due = None
            lesson.outcome_review_needed = False
            lesson.disruption_reason = text
            lesson.save()
            _clear_stale_test_date(lesson)
            recovery.log(lesson, text[:80], actor)
            recovery.fill_vacancy(lesson, now)
            return lesson
        if lesson.status != Lesson.Status.BOOKED:
            raise ScheduleError("Only a booked lesson can be cancelled.")
        if now >= lesson.start:
            raise ScheduleError("A lesson that has already started cannot be cancelled.")
        free_at = lesson.start - timedelta(hours=free_cancel_hours())
        lesson.status = (
            Lesson.Status.CANCELLED
            if now <= free_at
            else Lesson.Status.LATE_CANCELLED
        )
        lesson.save()
        _clear_stale_test_date(lesson)
        if lesson.status == Lesson.Status.LATE_CANCELLED:
            _finish_practice_course(lesson)
        recovery.log(lesson, lesson.get_status_display(), actor)
        recovery.fill_vacancy(lesson, now)
        return lesson


def _clear_stale_test_date(lesson):
    if lesson.purpose != "test":
        return
    record = getattr(lesson.learner, "licence_record", None)
    if not record or record.test_result != "pending":
        return
    has_other = Lesson.objects.filter(
        learner_id=lesson.learner_id, purpose="test", status__in=ACTIVE_STATUSES
    ).exclude(pk=lesson.pk).exists()
    if not has_other and record.test_date == timezone.localdate(lesson.start):
        sync_test(lesson.learner, None)


@_busy_guard
def save_training_draft(*, lesson_id, user, skill, note, now=None):
    now = now or timezone.now()
    if role_of(user) != "instructor":
        raise PermissionDenied
    hours = weather.forecast()
    with transaction.atomic():
        try:
            lesson = Lesson.objects.select_for_update().select_related("instructor").get(pk=lesson_id)
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        if lesson.instructor.user_id != user.pk:
            raise PermissionDenied
        if lesson.purpose == Lesson.Purpose.TEST:
            raise ScheduleError("Use the RTO checklist for test notes.")
        if lesson.change_pending or lesson.status != Lesson.Status.BOOKED or lesson.start > now:
            raise ScheduleError("Training notes are available from the start of a booked lesson until completion.")
        weather.apply_forecast([lesson], now, hours=hours)
        if getattr(lesson, "weather_hold", False):
            raise ScheduleError("Weather hold. Review the alert on the schedule before continuing.")
        # A lesson may end while the instructor is typing. Keep the draft for review.
        TrainingDraft.objects.update_or_create(
            lesson=lesson,
            defaults={
                "instructor": lesson.instructor,
                "skill": _clean_text(skill, field_name="skill", max_length=100, required=False),
                "note": _clean_text(note, field_name="training note", max_length=400),
            },
        )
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
                .select_related("instructor__profile", "learner")
                .get(pk=lesson_id)
            )
        except Lesson.DoesNotExist:
            raise ScheduleError("Lesson not found.")
        instructor = Instructor.objects.filter(user=user).first()
        if instructor is None or lesson.instructor_id != instructor.pk:
            raise PermissionDenied
        if lesson.learner.course_exit == Learner.Exit.WITHDRAWN:
            raise ScheduleError("This learner has withdrawn. Use office outcome review instead.")
        if lesson.change_pending or lesson.status != Lesson.Status.BOOKED:
            raise ScheduleError("Only a booked lesson can be completed once.")
        if lesson.purpose == "test":
            raise ScheduleError("Record the test outcome on the office licence form.")
        if now < lesson.end:
            raise ScheduleError("This lesson has not ended yet.")
        profile = getattr(lesson.instructor, "profile", None)
        lesson.skill = clean_skill
        lesson.rating = rating_value
        lesson.note = clean_note
        lesson.status = Lesson.Status.COMPLETED
        lesson.completed_at = now
        lesson.outcome_review_needed = False
        lesson.resolved_by = user
        lesson.instructor_rate_paise = getattr(profile, "hourly_paise", 0) or 0
        lesson.save()
        _finish_practice_course(lesson)
        TrainingDraft.objects.filter(lesson=lesson).delete()
        from academy.lesson_card import sync_milestone_from_lesson
        from academy.operations import match_fines_for_lesson
        match_fines_for_lesson(lesson)
        sync_milestone_from_lesson(lesson)
        return lesson


@_busy_guard
def flag_lesson_for_review(*, lesson_id, user, reason, now=None, expected_version=None):
    now = now or timezone.now()
    if role_of(user) != "instructor":
        raise PermissionDenied
    clean_reason = _clean_text(reason or "Learner did not attend", field_name="reason", max_length=200)
    with transaction.atomic():
        lesson = Lesson.objects.select_for_update().select_related("instructor").get(pk=lesson_id)
        _assert_version(lesson, expected_version)
        if lesson.instructor.user_id != user.pk:
            raise PermissionDenied
        if lesson.status != Lesson.Status.BOOKED or lesson.end > now:
            raise ScheduleError("Only an ended booked lesson can be flagged for office review.")
        lesson.outcome_review_needed = True
        lesson.outcome_review_reason = clean_reason
        lesson.save(update_fields=["outcome_review_needed", "outcome_review_reason", "updated_at"])
        return lesson


@_busy_guard
def resolve_lesson_outcome(*, lesson_id, outcome, actor, skill="", rating=None, note="", now=None, expected_version=None):
    """Audited office resolution for overdue or stranded lesson outcomes."""
    from . import recovery
    now = now or timezone.now()
    if role_of(actor) != "admin":
        raise PermissionDenied
    if outcome not in ("taught", "interrupted", "absent", "released"):
        raise ScheduleError("Choose a valid outcome: taught, interrupted, absent, or released.")
    with transaction.atomic():
        lesson = (
            Lesson.objects.select_for_update()
            .select_related("instructor__profile", "learner", "vehicle")
            .get(pk=lesson_id)
        )
        _assert_version(lesson, expected_version)
        if lesson.status != Lesson.Status.BOOKED:
            raise ScheduleError("Only a booked lesson can receive an office outcome.")
        if lesson.start > now:
            raise ScheduleError("This lesson has not started yet.")
        clean_note = _clean_text(note, field_name="note", max_length=400, required=False)
        if outcome == "taught":
            if lesson.purpose == "test":
                raise ScheduleError("Record the RTO test result on the learner's licence record.")
            clean_skill = _clean_text(skill or "General driving", field_name="skill", max_length=100)
            try:
                rating_value = int(rating)
            except (TypeError, ValueError):
                raise ScheduleError("Choose a rating from 1 to 5.")
            if not 1 <= rating_value <= 5:
                raise ScheduleError("Choose a rating from 1 to 5.")
            profile = getattr(lesson.instructor, "profile", None)
            lesson.status = Lesson.Status.COMPLETED
            lesson.skill = clean_skill
            lesson.rating = rating_value
            lesson.note = clean_note or "Resolved by office"
            lesson.completed_at = now
            lesson.outcome_review_needed = False
            lesson.outcome_review_reason = ""
            lesson.resolved_by = actor
            lesson.instructor_rate_paise = getattr(profile, "hourly_paise", 0) or 0
            lesson.save()
            _finish_practice_course(lesson)
            TrainingDraft.objects.filter(lesson=lesson).delete()
            from academy.lesson_card import sync_milestone_from_lesson
            from academy.operations import match_fines_for_lesson
            match_fines_for_lesson(lesson)
            sync_milestone_from_lesson(lesson)
            recovery.log(lesson, "Office outcome: taught", actor)
            return lesson
        if outcome == "interrupted":
            lesson.outcome_review_needed = False
            lesson.outcome_review_reason = ""
            lesson.resolved_by = actor
            recovery.flag(lesson, clean_note or "Lesson interrupted", now)
            recovery.log(lesson, "Office outcome: interrupted", actor)
            recovery.retry([lesson.pk], now=now, actor=actor)
            return lesson
        if outcome == "absent":
            if lesson.purpose != "practice":
                raise ScheduleError("Use release for trial or test no-shows so no paid credit is consumed.")
            lesson.status = Lesson.Status.NO_SHOW
            lesson.note = clean_note or "Learner absent (confirmed by office)"
            lesson.outcome_review_needed = False
            lesson.outcome_review_reason = ""
            lesson.resolved_by = actor
            lesson.save()
            _finish_practice_course(lesson)
            TrainingDraft.objects.filter(lesson=lesson).delete()
            recovery.log(lesson, "Office outcome: learner absent", actor)
            return lesson
        lesson.outcome_review_needed = False
        lesson.outcome_review_reason = ""
        lesson.resolved_by = actor
        lesson.save(update_fields=["outcome_review_needed", "outcome_review_reason", "resolved_by", "updated_at"])
        return cancel_lesson(lesson_id=lesson.pk, school=True, reason=clean_note or "Released by office review", now=now, actor=actor)


def test_check_stage(lesson, *, now=None, demo=False):
    now = now or timezone.now()
    is_test = lesson.purpose == Lesson.Purpose.TEST
    if not is_test:
        stage = "non_test"
    elif now < lesson.start:
        stage = "before"
    elif now < lesson.end:
        stage = "during"
    else:
        stage = "after"
    return {
        "stage": stage,
        "is_test": is_test,
        "is_demo": bool(demo),
        "can_notes": (is_test and now >= lesson.start) or bool(demo),
        "can_post_test": (is_test and now >= lesson.end) or bool(demo),
    }


@_busy_guard
def save_test_checklist(
    *,
    lesson_id,
    user,
    data,
    action="notes",
    demo=False,
    now=None,
):
    now = now or timezone.now()
    if role_of(user) != "instructor":
        raise PermissionDenied
    if action not in ("notes", "post_test"):
        raise ScheduleError("Unknown checklist action.")
    clean_notes = _clean_text(
        data.get("notes", ""),
        field_name="test notes",
        max_length=400,
        required=False,
    )
    has_issue = bool(data.get("has_issue"))
    mark_outage = bool(data.get("mark_outage"))
    clean_issue = ""
    if action == "post_test" and has_issue:
        clean_issue = _clean_text(
            data.get("issue_note", ""),
            field_name="issue details",
            max_length=200,
            required=True,
        )

    hours = weather.forecast()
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
        if lesson.change_pending or lesson.status not in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED):
            raise ScheduleError("Checklists are only available for booked or completed slots.")
        weather.apply_forecast([lesson], now, hours=hours)
        if getattr(lesson, "weather_hold", False):
            raise ScheduleError("Weather hold. Review the alert on the schedule before continuing.")
        stage = test_check_stage(lesson, now=now, demo=demo)
        if not stage["is_test"] and not demo:
            raise ScheduleError(
                "Test checklists are only available for RTO test slots unless demo mode is on."
            )
        if action == "notes" and not stage["can_notes"]:
            raise ScheduleError(
                "Test notes open when the test begins. Turn on demo mode to preview early."
            )
        if action == "post_test" and not stage["can_post_test"]:
            raise ScheduleError(
                "Post-test odometer and issue updates open after the test ends. Turn on demo mode to preview early."
            )

        profile, _ = VehicleProfile.objects.select_for_update().get_or_create(
            vehicle=lesson.vehicle,
            defaults={
                "transmission": (
                    VehicleProfile.Transmission.GEARLESS
                    if lesson.vehicle.kind == Vehicle.Kind.SCOOTER
                    else VehicleProfile.Transmission.MANUAL
                ),
                "service_interval_km": (
                    3000 if lesson.vehicle.kind == Vehicle.Kind.SCOOTER else 5000
                ),
            },
        )
        checklist, _created = TestChecklist.objects.select_for_update().get_or_create(
            lesson=lesson,
            defaults={
                "instructor": instructor,
                "vehicle": lesson.vehicle,
                "odometer_before_km": profile.odometer_km,
            },
        )
        if checklist.odometer_before_km is None:
            checklist.odometer_before_km = profile.odometer_km

        for field_name, _label in ALL_CHECK_FIELDS:
            setattr(checklist, field_name, bool(data.get(field_name)))
        checklist.notes = clean_notes
        checklist.notes_saved_at = now
        checklist.is_demo = checklist.is_demo or bool(
            demo and (not stage["is_test"] or now < lesson.end)
        )

        outage = None
        impacted = []
        if action == "post_test":
            raw_odo = data.get("odometer_after_km")
            if raw_odo is None or raw_odo == "":
                raise ScheduleError("Enter the odometer reading after the test.")
            try:
                if isinstance(raw_odo, bool):
                    raise ValueError
                odometer_after = int(raw_odo)
            except (TypeError, ValueError):
                raise ScheduleError("Enter a valid odometer reading in km.")
            if odometer_after < 0:
                raise ScheduleError("Odometer reading cannot be negative.")
            if odometer_after < profile.odometer_km:
                raise ScheduleError(
                    f"Odometer cannot be lower than the current reading ({profile.odometer_km:,} km)."
                )
            if odometer_after < checklist.odometer_before_km:
                raise ScheduleError(
                    f"Odometer cannot be lower than the start reading ({checklist.odometer_before_km:,} km)."
                )

            profile.odometer_km = odometer_after
            profile.updated_by = user
            profile.save(update_fields=["odometer_km", "updated_by", "updated_at"])

            checklist.odometer_after_km = odometer_after
            checklist.has_issue = has_issue
            checklist.issue_note = clean_issue if has_issue else ""
            if has_issue:
                checklist.reviewed_at = None
                checklist.reviewed_by = None
            checklist.post_test_submitted_at = now

            if has_issue and mark_outage:
                outage, _created_outage, impacted = _record_outage(
                    vehicle=lesson.vehicle,
                    reason=clean_issue,
                    reported_by=user,
                    ends_at=None,
                    now=now,
                )
                checklist.outage = outage

        checklist.save()
        return checklist, outage, impacted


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
        incoming_reason = clean_reason
        clean_reason = existing.reason or incoming_reason
        if existing.ends_at is not None and (ends_at is None or ends_at > existing.ends_at):
            outage.ends_at = ends_at
            if incoming_reason and incoming_reason not in existing.reason:
                outage.reason = f"{existing.reason} · {incoming_reason}"[:200] if existing.reason else incoming_reason
            outage.save(update_fields=["ends_at", "reason"])
            clean_reason = outage.reason
        elif outage.ends_at is None and ends_at is not None:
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
        affected = affected.filter(start__lt=outage.ends_at + timedelta(minutes=60))
        affected_ids = [
            pk for pk, start, buffer in affected.values_list("pk", "start", "learner__pickup_minutes")
            if start - timedelta(minutes=buffer) < outage.ends_at
        ]
    else:
        affected_ids = list(affected.values_list("pk", flat=True))
    if affected_ids:
        Lesson.objects.filter(pk__in=affected_ids).update(
            status=Lesson.Status.NEEDS_RESCHEDULE, disruption_reason=disruption,
            change_pending=False, recovery_due=None, updated_at=now,
        )
    impacted = list(
        Lesson.objects.filter(pk__in=affected_ids)
        .select_related("learner", "instructor", "vehicle")
        .order_by("start", "pk")
    )
    return outage, created, impacted


def _vehicle_report_lesson(user, lesson_id, vehicle_id):
    if role_of(user) != "instructor":
        raise PermissionDenied
    try:
        lesson = (
            Lesson.objects.select_for_update()
            .select_related("vehicle", "instructor")
            .get(pk=lesson_id)
        )
    except Lesson.DoesNotExist:
        raise ScheduleError("Lesson not found.")
    if lesson.instructor.user_id != user.pk:
        raise PermissionDenied
    if vehicle_id is not None and str(lesson.vehicle_id) != str(vehicle_id):
        raise ScheduleError("The vehicle assignment changed. Check the schedule before reporting.")
    return lesson


@_busy_guard
def report_vehicle_issue(*, user, lesson_id, vehicle_id, note):
    with transaction.atomic():
        lesson = _vehicle_report_lesson(user, lesson_id, vehicle_id)
        if lesson.status not in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED):
            raise ScheduleError("Only booked or completed lessons can have vehicle issues.")
        return VehicleIssue.objects.get_or_create(
            lesson=lesson,
            vehicle=lesson.vehicle,
            instructor=lesson.instructor,
            note=_clean_text(note, field_name="issue description", max_length=160),
            reviewed_at=None,
        )


@_busy_guard
def report_breakdown(*, user, lesson_id, reason="", now=None, vehicle_id=None):
    now = now or timezone.now()
    with transaction.atomic():
        lesson = _vehicle_report_lesson(user, lesson_id, vehicle_id)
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
        if outage.ends_at is not None and outage.ends_at <= now:
            raise ScheduleError("This outage is already closed.")
        if now <= outage.starts_at:
            raise ScheduleError("The outage cannot close before it opens.")
        outage.ends_at = now
        outage.save()
        return outage


@_busy_guard
def add_instructor_block(*, instructor_id, starts_at, ends_at, reason, actor=None):
    clean = _clean_text(reason or "Instructor unavailable", field_name="reason", max_length=200)
    with transaction.atomic():
        instructor = Instructor.objects.get(pk=instructor_id)
        if ends_at is not None and ends_at <= starts_at:
            raise ScheduleError("Block end time must be after start time.")
        existing = (
            InstructorBlock.objects.select_for_update()
            .filter(instructor=instructor, starts_at__lte=ends_at if ends_at else starts_at)
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=starts_at))
            .first()
        )
        if existing:
            if ends_at is None or (existing.ends_at and ends_at > existing.ends_at):
                existing.ends_at = ends_at
                existing.save(update_fields=["ends_at"])
            return existing
        return InstructorBlock.objects.create(
            instructor=instructor,
            starts_at=starts_at,
            ends_at=ends_at,
            reason=clean,
            created_by=actor if actor and actor.is_authenticated else None,
        )


@_busy_guard
def close_instructor_block(*, block_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        block = InstructorBlock.objects.select_for_update().filter(pk=block_id).first()
        if not block:
            raise ScheduleError("Availability block not found.")
        if block.ends_at is not None and block.ends_at <= now:
            raise ScheduleError("This instructor is already back on duty.")
        if now <= block.starts_at:
            block.delete()
            return block
        block.ends_at = now
        block.save(update_fields=["ends_at"])
        return block


@_busy_guard
def mark_instructor_leave(*, instructor_id, date, reason="", now=None, actor=None):
    now = now or timezone.now()
    if date < timezone.localdate(now):
        raise ScheduleError("Choose today or a future date for leave.")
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
        LeaveRequest.objects.filter(instructor=instructor, date=date, status="pending").update(
            status="approved", decided_at=now, decided_by=actor
        )
        day_start, day_end = _local_bounds(date)
        # Clear pending move proposals targeting the instructor on that leave day.
        from . import recovery
        proposed_rows = list(
            Lesson.objects.select_for_update().filter(
                status=Lesson.Status.BOOKED,
                change_pending=True,
                proposed_instructor=instructor,
                proposed_start__gte=day_start,
                proposed_start__lt=day_end,
            )
        )
        for prop in proposed_rows:
            recovery._clear_proposal(prop)
            recovery.log(prop, f"Proposal cleared (instructor {instructor.code} on leave)"[:80], actor, instructor=instructor)
        # Route already-started/in-progress booked lessons to office outcome review.
        Lesson.objects.select_for_update().filter(
            instructor=instructor,
            status=Lesson.Status.BOOKED,
            start__gte=day_start,
            start__lte=now,
            end__gt=now,
        ).update(
            outcome_review_needed=True,
            outcome_review_reason=f"Instructor {instructor.code} on leave",
            updated_at=now,
        )
        affected_ids = list(
            Lesson.objects.select_for_update()
            .filter(
                instructor=instructor,
                status=Lesson.Status.BOOKED,
                start__gte=day_start,
                start__lt=day_end,
                start__gt=now,
            )
            .values_list("pk", flat=True)
        )
        if affected_ids:
            Lesson.objects.filter(pk__in=affected_ids).update(
                status=Lesson.Status.NEEDS_RESCHEDULE,
                disruption_reason=f"Instructor {instructor.code} on leave",
                change_pending=False, recovery_due=None, updated_at=now,
            )
        impacted = list(
            Lesson.objects.filter(pk__in=affected_ids)
            .select_related("learner", "instructor", "vehicle")
            .order_by("start", "pk")
        )
        return leave, created, impacted


def suggest_vehicles_for_lesson(lesson):
    populate_suggestions([lesson])
    return lesson.suggestions


def populate_suggestions(lessons):
    """Share fleet, workload and conflict reads across the recovery board."""
    from .fleet import REPEATED_OUTAGE_DAYS, rank_vehicles_for_equalisation

    if not lessons:
        return
    days = {timezone.localdate(row.start) for row in lessons}
    start = _local_bounds(min(days))[0]
    end = _local_bounds(max(days))[1]
    vehicles = list(Vehicle.objects.select_related("profile").order_by("code"))
    since = timezone.now() - timedelta(days=REPEATED_OUTAGE_DAYS)
    counts = Counter()
    outages = defaultdict(list)
    for vid, opened, closed in VehicleOutage.objects.filter(
        Q(starts_at__gte=since) | Q(ends_at__isnull=True) | Q(ends_at__gt=start)
    ).values_list("vehicle_id", "starts_at", "ends_at"):
        if opened >= since:
            counts[vid] += 1
        outages[vid].append((opened, closed))

    busy = defaultdict(list)
    minutes = Counter()
    rows = Lesson.objects.filter(
        Q(start__gte=start, start__lt=end) | Q(change_pending=True, proposed_start__gte=start, proposed_start__lt=end),
        status__in=(*ACTIVE_STATUSES, Lesson.Status.COMPLETED),
    ).values_list(
        "pk", "vehicle_id", "start", "end", "status", "learner__pickup_minutes",
        "proposed_vehicle_id", "proposed_start", "proposed_end", "change_pending",
    )
    for pk, vid, begins, ends, status, buffer, proposed_vehicle, proposed_start, proposed_end, pending in rows:
        if pending and proposed_start and proposed_end:
            busy[proposed_vehicle or vid, timezone.localdate(proposed_start)].append(
                (pk, proposed_start - timedelta(minutes=buffer), proposed_end)
            )
        key = (vid, timezone.localdate(begins))
        if status in ACTIVE_STATUSES:
            busy[key].append((pk, begins - timedelta(minutes=buffer), ends))
        if status != Lesson.Status.NEEDS_RESCHEDULE:
            minutes[key] += int((ends - begins).total_seconds() // 60)

    for lesson in lessons:
        day = timezone.localdate(lesson.start)
        kind = COURSES.get(lesson.effective_course_code, {}).get("kind")
        candidates = []
        for vehicle in vehicles:
            if vehicle.kind != kind or vehicle_issue(vehicle, day):
                continue
            key = (vehicle.pk, day)
            pickup = lesson.start - timedelta(minutes=lesson.learner.pickup_minutes)
            if any(a < lesson.end and (b is None or b > pickup)
                   for a, b in outages[vehicle.pk]):
                continue
            if any(pk != lesson.pk and a < lesson.end and b > pickup
                   for pk, a, b in busy[key]):
                continue
            candidates.append({
                "vehicle": vehicle, "profile": vehicle.profile,
                "minutes": minutes[key], "recent_outages": counts[vehicle.pk],
            })
        lesson.suggestions = rank_vehicles_for_equalisation(candidates, today=day)


def _lesson_display(lesson):
    local = timezone.localtime(lesson.start)
    return (
        f"{local:%a %d %b, %H:%M} · {lesson.learner.name} · "
        f"{lesson.vehicle.code} · {lesson.instructor.code}"
    )


def instructor_tasks(instructor, now):
    assigned = Lesson.objects.filter(
        instructor=instructor, change_pending=False, outcome_review_needed=False
    ).select_related("learner", "vehicle")
    notes = assigned.filter(status=Lesson.Status.BOOKED, end__lte=now).exclude(
        purpose=Lesson.Purpose.TEST
    )
    tests = assigned.filter(
        purpose=Lesson.Purpose.TEST,
        status__in=(Lesson.Status.BOOKED, Lesson.Status.COMPLETED),
        start__lte=now,
        test_checklist__post_test_submitted_at__isnull=True,
    ).select_related("test_checklist")
    return notes, tests


def summary(user):
    result = {
        "next_lesson": "",
        "next_booking": None,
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
        result["next_booking"] = {
            "pending": upcoming.change_pending,
            "start": upcoming.start,
            "learner": upcoming.learner.name,
            "vehicle": upcoming.vehicle.code,
            "instructor": upcoming.instructor.code,
        }
    return result
