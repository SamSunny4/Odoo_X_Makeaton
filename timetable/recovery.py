"""School disruptions reserve one lesson until a learner decides or time runs out."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import services as s, weather
from .models import Lesson, ScheduleEvent, WaitEntry

HOLD = timedelta(hours=24)
LOOKAHEAD = 7


def snapshot(row):
    return f"{timezone.localtime(row.start):%d %b %Y %H:%M} / {row.instructor.code} / {row.vehicle.code}"


def log(row, action, actor=None, previous="", instructor=None):
    ScheduleEvent.objects.create(lesson=row, actor=actor, action=action, previous=previous,
                                 current=snapshot(row), instructor=instructor)


def deadline_for(start, pickup_minutes, now):
    return min(now + HOLD, start - timedelta(minutes=pickup_minutes))


def deadline(row, now):
    return deadline_for(row.start, row.learner.pickup_minutes, now)


def flag(row, reason, now):
    row.status = "needs_reschedule"
    row.change_pending = False
    row.disruption_reason = reason
    row.recovery_due = min(now + HOLD, row.start) if row.start > now else now + HOLD
    row.save()


def choices(row, now, hours):
    from academy.booking import available

    local = timezone.localtime(row.start)
    learner = row.learner
    preference = learner.preferred_time.lower()
    hour = 16 if "even" in preference else 13 if "after" in preference else 6
    first = max(local.date(), timezone.localdate(now))
    for offset in range(1 if row.purpose == "test" else LOOKAHEAD + 1):
        day = first + timedelta(days=offset)
        original_day = day == local.date()
        if row.purpose == "test" and not original_day:
            return
        earliest = local.time() if original_day else s.SCHOOL_OPEN
        try:
            slots = available(
                learner, day, earliest, row.purpose, row, limit=64, recovery=True, now=now,
                preferred_id=learner.preferred_instructor_id, car_id=row.vehicle_id,
                excluded_coach=row.instructor_id if original_day and row.disruption_reason == "Instructor absent or late" else None,
                require_login=True,
                enrolment=row.enrolment,
            )
        except s.ScheduleError:
            continue
        if not original_day:
            slots.sort(key=lambda slot: (slot["start"].hour < hour, not slot["matched"]))
        for slot in slots:
            if row.purpose == "test" and slot["start"] != row.start:
                return
            if hours and weather.conditions(Lesson(start=slot["start"], end=slot["end"]), hours)[0]:
                continue
            yield slot


@transaction.atomic
def retry(ids, *, now=None, actor=None, hours=None, incident=False):
    now = now or timezone.now()
    if hours is None:
        hours = weather.forecast()
    rows = Lesson.objects.select_for_update().select_related("learner", "vehicle", "instructor").filter(
        pk__in=ids, status="needs_reschedule").order_by("start", "pk")
    count = 0
    for row in rows:
        if incident:
            log(row, row.disruption_reason[:80], actor, instructor=row.instructor)
        if not row.recovery_due:
            flag(row, row.disruption_reason, now)
        if row.recovery_due <= now:
            release(row, "Recovery window expired", now)
            continue
        for slot in choices(row, now, hours):
            start = timezone.localtime(slot["start"])
            try:
                s.resolve_disruption(lesson_id=row.pk, instructor_id=slot["coach"].pk,
                                     vehicle_id=slot["car"].pk, date=start.date(),
                                     start_time=start.time(), now=now, actor=actor)
            except s.BusyError:
                raise
            except s.ScheduleError:
                continue
            count += 1
            break
    return count


def incident_summary(rows, actor):
    offered = retry([row.pk for row in rows], actor=actor, incident=True) if rows else 0
    return f"Lessons affected: {len(rows)}. Replacement offers: {offered}. For review: {len(rows) - offered}."


def release(row, reason, now, actor=None):
    s.cancel_lesson(lesson_id=row.pk, school=True, reason=reason, now=now, actor=actor)


@transaction.atomic
def respond(pk, learner, version, decision, actor, now=None):
    now = now or timezone.now()
    row = Lesson.objects.select_for_update().select_related(
        "learner", "instructor", "vehicle", "proposed_instructor", "proposed_vehicle"
    ).filter(
        pk=pk, learner=learner, status="booked", change_pending=True, updated_at=version
    ).first()
    if not row or decision not in ("accept", "decline"):
        raise s.ScheduleError("This offer has changed. Check your schedule.")
    if row.has_proposal and row.start <= now:
        _clear_proposal(row)
        log(row, "Proposal expired (original started)", actor)
        return "Proposal expired because the original lesson time has already started."
    if (row.recovery_due or deadline_for(row.offer_start, row.learner.pickup_minutes, row.updated_at)) <= now:
        if row.has_proposal:
            _clear_proposal(row)
            log(row, "Proposal expired", actor)
            return "Proposal expired. Your original booking is unchanged."
        release(row, "Offer expired", now)
        return "Offer expired. No credit charged."
    if decision == "decline":
        if row.has_proposal:
            _clear_proposal(row)
            log(row, "Move proposal declined", actor)
            return "Proposed change declined. Your original booking is unchanged."
        release(row, "Offer declined", now, actor)
        return "Offer declined. No credit charged."
    if row.start <= now:
        release(row, "Offer expired", now)
        return "Offer expired because the lesson time has already started. No credit charged."
    if row.has_proposal:
        old_slot = {
            "purpose": row.purpose,
            "start": row.start,
            "end": row.end,
            "vehicle": row.vehicle,
            "learner_id": row.learner_id,
        }
        before = snapshot(row)
        target_start = row.proposed_start
        target_end = row.proposed_end
        target_coach = row.offer_instructor
        target_car = row.offer_vehicle
        s._validate_slot(
            row.learner, target_coach, target_car, target_start, target_end,
            now=now, exclude_lesson_id=row.pk, purpose=row.purpose, enrolment=row.enrolment,
        )
        candidate = Lesson(pk=row.pk, start=target_start, end=target_end, status="booked", updated_at=row.updated_at)
        weather.apply_forecast([candidate], now)
        if candidate.weather_hold:
            raise s.ScheduleError("Weather hold in effect. Please contact the office.")
        row.start = target_start
        row.end = target_end
        row.instructor = target_coach
        row.vehicle = target_car
        row.proposed_start = None
        row.proposed_end = None
        row.proposed_instructor = None
        row.proposed_vehicle = None
        row.change_pending = False
        row.recovery_due = None
        row.save()
        if row.purpose == "test":
            s.sync_test(row.learner, timezone.localdate(row.start))
        log(row, "Offer accepted", actor, before)
        if row.purpose == "practice" and old_slot["start"] > now:
            fill_vacancy(old_slot, now)
        return "Lesson confirmed."
    s._validate_slot(row.learner, row.instructor, row.vehicle, row.start, row.end,
                     now=now, exclude_lesson_id=row.pk, purpose=row.purpose, enrolment=row.enrolment)
    weather.apply_forecast([row], now)
    if row.weather_hold:
        raise s.ScheduleError("Weather hold in effect. Please contact the office.")
    row.change_pending = False
    row.recovery_due = None
    row.save()
    if row.purpose == "test":
        s.sync_test(row.learner, timezone.localdate(row.start))
    log(row, "Offer accepted", actor)
    return "Lesson confirmed."


def _clear_proposal(row):
    row.change_pending = False
    row.proposed_start = None
    row.proposed_end = None
    row.proposed_instructor = None
    row.proposed_vehicle = None
    row.recovery_due = None
    row.save()


def fill_vacancy(row, now):
    """Offer a released practice time to the first eligible opted-in learner."""
    from academy.booking import available

    if isinstance(row, dict):
        purpose = row["purpose"]
        start = row["start"]
        end = row["end"]
        vehicle = row["vehicle"]
        learner_id = row["learner_id"]
    else:
        purpose = row.purpose
        start = row.start
        end = row.end
        vehicle = row.vehicle
        learner_id = row.learner_id

    if purpose != "practice" or start <= now:
        return
    local = timezone.localtime(start)
    queue = WaitEntry.objects.select_for_update().filter(day=local.date()).exclude(
        learner_id=learner_id).select_related("learner")
    if not queue.exists() or weather.conditions(Lesson(start=start, end=end), weather.forecast())[0]:
        return
    for entry in queue:
        from core.models import CourseEnrolment

        person = entry.learner
        if person.course_exit == "withdrawn":
            continue
        # Consider primary enrolment AND any active secondary enrolment matching vehicle.kind.
        candidates = []
        if not person.course_exit and (s.get_course(person.course_code) or {}).get("kind") == vehicle.kind:
            primary_enr = CourseEnrolment.objects.filter(learner=person, is_primary=True).first()
            candidates.append(primary_enr)
        for sec in CourseEnrolment.objects.filter(learner=person, is_primary=False, course_exit="").order_by("enrolled_at", "pk"):
            if (s.get_course(sec.course_code) or {}).get("kind") == vehicle.kind:
                candidates.append(sec)
        chosen_enr = None
        has_candidate = False
        for cand in candidates:
            if s._credit_totals(person, enrolment=cand)["available"] > 0:
                chosen_enr = cand
                has_candidate = True
                break
        if not has_candidate:
            continue
        if Lesson.objects.filter(learner=person, status__in=s.ACTIVE_STATUSES, start__date=entry.day,
                                 purpose="practice").exists():
            continue
        try:
            slots = available(person, entry.day, local.time(), "practice", limit=64,
                              preferred_id=person.preferred_instructor_id, recovery=True, now=now,
                              require_login=True, enrolment=chosen_enr)
            if not slots or slots[0]["start"] != start or slots[0]["end"] > end:
                continue
            slot = slots[0]
            offer = s.create_lesson(learner_id=person.pk, instructor_id=slot["coach"].pk,
                                    vehicle_id=slot["car"].pk, date=entry.day,
                                    start_time=local.time(), now=now, require_login=True,
                                    enrolment_id=chosen_enr.pk if chosen_enr else None)
        except s.BusyError:
            raise
        except s.ScheduleError:
            continue
        offer.change_pending = True
        offer.recovery_due = deadline(offer, now)
        offer.save()
        log(offer, "Waitlist offer")
        entry.delete()
        break


def sweep(now=None, *, scope=None, actor=None):
    """One maintenance pass. Read weather before taking a write lock."""
    now = now or timezone.now()
    hours = weather.forecast()
    with transaction.atomic():
        base = Lesson.objects.select_for_update().select_related(
            "learner", "vehicle__profile", "instructor__profile")
        if scope is not None:
            base = base.filter(**scope)
        else:
            WaitEntry.objects.filter(day__lt=timezone.localdate(now)).delete()
        pending = base.filter(status="booked", change_pending=True)
        for row in pending:
            due = row.recovery_due or deadline_for(row.offer_start, row.learner.pickup_minutes, row.updated_at)
            if due <= now or (row.has_proposal and row.start <= now):
                if row.has_proposal:
                    _clear_proposal(row)
                    log(row, "Proposal expired", actor)
                else:
                    release(row, "Offer expired", now)
                continue
            if row.has_proposal:
                from .models import InstructorLeave
                p_start = row.proposed_start
                p_end = row.proposed_end
                p_local = timezone.localtime(p_start)
                p_coach = row.offer_instructor
                p_car = row.offer_vehicle
                p_issue = (
                    s.vehicle_issue(p_car, p_local.date())
                    or s.instructor_issue(p_coach, p_car.kind, p_local.date())
                    or ("Instructor on leave" if InstructorLeave.objects.filter(instructor=p_coach, date=p_local.date()).exists() else None)
                    or ("Instructor unavailable" if s.instructor_block_exists(p_coach, p_start - timedelta(minutes=row.learner.pickup_minutes), p_end) else None)
                    or ("Vehicle out of service" if s._vehicle_outage_exists(p_car, p_start - timedelta(minutes=row.learner.pickup_minutes), p_end) else None)
                )
                if p_issue:
                    _clear_proposal(row)
                    log(row, f"Proposal cleared ({p_issue})"[:80], actor, instructor=p_coach)
        future = list(base.filter(status="booked", start__gt=now))
        weather.apply_forecast(future, now, hours=hours)
        from .models import InstructorLeave
        for row in future:
            if row.learner.course_exit == "withdrawn":
                release(row, "Learner withdrawn", now, actor)
                continue
            local = timezone.localtime(row.start)
            issue = s.vehicle_issue(row.vehicle, local.date()) or s.instructor_issue(
                row.instructor, row.vehicle.kind, local.date())
            if not issue and InstructorLeave.objects.filter(instructor=row.instructor, date=local.date()).exists():
                issue = f"Instructor {row.instructor.code} on leave"
            if not issue and s.instructor_block_exists(
                row.instructor, row.start - timedelta(minutes=row.learner.pickup_minutes), row.end
            ):
                issue = "Instructor unavailable"
            if (local - timedelta(minutes=row.learner.pickup_minutes)).time() < row.instructor.shift_start or (
                    timezone.localtime(row.end).time() > row.instructor.shift_end):
                issue = "Instructor shift changed"
            if row.weather_hold and row.start <= now + timedelta(hours=3):
                issue = "Weather hold"
            if issue:
                flag(row, issue, now)
                log(row, issue[:80], actor, instructor=row.instructor)
        return retry(list(base.filter(status="needs_reschedule").values_list("pk", flat=True)),
                     now=now, hours=hours, actor=actor)
