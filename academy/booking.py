from collections import Counter
from datetime import time, timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from core.courses import COURSES
from core.models import Learner, Instructor, Vehicle
from core.roles import require_role, role_of
from timetable import services as s
from timetable.models import Lesson, InstructorLeave, VehicleOutage


def profile(request, pk):
    records = Learner.objects.all()
    if role_of(request.user) != "admin":
        records = records.filter(user=request.user)
    return get_object_or_404(records, pk=pk)


def available(learner, day, earliest, purpose, original=None, limit=3):
    if learner.course_exit == Learner.Exit.WITHDRAWN:
        raise s.ScheduleError("This learner has withdrawn.")
    course = COURSES[learner.course_code]
    kind = course["kind"]
    now = timezone.now()
    if purpose == "test":
        s.check_test_date(learner, day)
    if original and original.purpose != purpose:
        raise s.ScheduleError("Refresh the original booking.")
    if not original and purpose == "practice" and learner.stage != "enrolled":
        raise s.ScheduleError("Enrol the learner before scheduling paid lessons.")
    if not original and purpose == "practice" and s._credit_totals(learner)["available"] <= 0:
        raise s.ScheduleError("All credits are used or reserved. Ask the office about another lesson.")
    if not original and purpose != "practice" and Lesson.objects.filter(
        learner=learner, purpose=purpose, status__in=s.ACTIVE_STATUSES
    ).exists():
        raise s.ScheduleError("An active reservation already exists.")
    lower, upper = s._local_bounds(day)
    absent = InstructorLeave.objects.filter(date=day).values("instructor_id")
    coaches = [i for i in Instructor.objects.select_related("profile").exclude(pk__in=absent)
               if not s.instructor_issue(i, kind, day)]
    cars = [v for v in Vehicle.objects.filter(kind=kind).select_related("profile")
            if not s.vehicle_issue(v, day)]
    outages = list(VehicleOutage.objects.filter(starts_at__lt=upper)
                   .exclude(ends_at__lte=lower))
    active = Lesson.objects.filter(start__gte=lower, start__lt=upper, status__in=s.ACTIVE_STATUSES)
    if original:
        active = active.exclude(pk=original.pk)
    rows = list(active.select_related("learner"))
    past = list(Lesson.objects.filter(learner=learner, status="completed", purpose="practice")
                .values_list("vehicle_id", "instructor_id"))
    familiar = Counter(v for v, i in past)
    usual = Counter(i for v, i in past)
    minutes = Counter()
    for row in rows:
        minutes[row.vehicle_id] += (row.end - row.start).seconds // 60
    prefer = learner.instructor_preference.lower()
    result = []
    start = max(s._aware(day, earliest), s._aware(day, s.SCHOOL_OPEN))
    duration = timedelta(minutes=course["minutes"])
    while start + duration <= s._aware(day, s.SCHOOL_CLOSE):
        end = start + duration
        pickup = start - timedelta(minutes=learner.pickup_minutes)
        blocked = [r for r in rows if pickup < r.end and
                   r.start - timedelta(minutes=r.learner.pickup_minutes) < end]
        if start > now and not any(r.learner_id == learner.pk for r in blocked):
            free_staff = [i for i in coaches if s._aware(day, i.shift_start) <= pickup
                          and end <= s._aware(day, i.shift_end)
                          and not any(r.instructor_id == i.pk for r in blocked)]
            free_cars = [v for v in cars if not any(r.vehicle_id == v.pk for r in blocked)
                         and not any(o.vehicle_id == v.pk and o.starts_at < end and
                                     (not o.ends_at or o.ends_at > pickup) for o in outages)]
            if free_staff and free_cars:
                def preferred(i):
                    return bool(prefer and (i.code.lower() in prefer or i.name.lower() in prefer or
                                (("woman" in prefer or "female" in prefer) and i.profile.woman_instructor)))
                coach = min(free_staff, key=lambda i: (not preferred(i), -usual[i.pk], i.code))
                car = min(free_cars, key=lambda v: (-familiar[v.pk], minutes[v.pk],
                                                     v.profile.daily_cost_paise, v.code))
                result.append(dict(start=start, end=end, coach=coach, car=car,
                                   previous=familiar[car.pk], minutes=minutes[car.pk],
                                   matched=preferred(coach)))
                if len(result) == limit:
                    break
        start += timedelta(minutes=15)
    return result


@require_role("admin", "learner")
@require_http_methods(["GET", "POST"])
def slots(request, pk):
    person = profile(request, pk)
    admin = role_of(request.user) == "admin"
    today = timezone.localdate()
    data = request.GET
    original = None
    if data.get("move"):
        if not data["move"].isdecimal() or len(data["move"]) > 18:
            raise PermissionDenied
        original = get_object_or_404(Lesson, pk=data["move"], learner=person, status__in=s.ACTIVE_STATUSES)
    purpose = original.purpose if original else data.get("purpose", "practice")
    if purpose not in Lesson.Purpose.values or (not admin and (
        purpose != "practice" or person.stage != "enrolled" or
        (original and original.status != "booked")
    )):
        raise PermissionDenied
    default = today + timedelta(days=1)
    if purpose == "test":
        record = getattr(person, "licence_record", None)
        if record and record.ll_issue_date:
            default = max(default, record.test_date or record.ll_issue_date + timedelta(days=30))
    if original:
        default = max(today, timezone.localdate(original.start))
    morning = person.preferred_time.lower()
    earliest = time(13 if "after" in morning else 16 if "even" in morning else 6)
    day = default
    options = []
    error = ""
    try:
        if data.get("day"):
            day = today.fromisoformat(data["day"])
        if not today <= day <= today + timedelta(days=365):
            raise s.ScheduleError("Choose a date within the next year.")
        if data.get("after"):
            earliest = time.fromisoformat(data["after"])
        if original and original.status == "booked" and original.start <= timezone.now():
            raise s.ScheduleError("This lesson has already started.")
        if not admin and original and original.start < timezone.now() + timedelta(minutes=s.FREE_CANCEL_MINUTES):
            raise s.ScheduleError("Within three hours, contact the office to change a lesson.")
        options = available(person, day, earliest, purpose, original)
        if request.method == "POST":
            selected = next((o for o in options if
                f"{o['start']:%H%M}-{o['coach'].pk}-{o['car'].pk}" == request.POST.get("choice")), None)
            if not selected:
                raise s.ScheduleError("This option changed. Choose a current time below.")
            args = dict(instructor_id=selected["coach"].pk, vehicle_id=selected["car"].pk,
                        date=day, start_time=selected["start"].time())
            with transaction.atomic():
                if original:
                    current = get_object_or_404(Lesson, pk=original.pk, learner=person)
                    if current.status != original.status or current.updated_at.isoformat() != request.POST.get("version"):
                        raise s.ScheduleError("The original lesson changed. Refresh the schedule.")
                    action = s.move_lesson if current.status == "booked" else s.resolve_disruption
                    updated = action(lesson_id=current.pk, **args)
                    if not admin:
                        Lesson.objects.filter(pk=updated.pk).update(change_pending=False)
                else:
                    s.create_lesson(learner_id=person.pk, purpose=purpose, **args)
            messages.success(request, f"{selected['car'].code} confirmed for {day} at {selected['start']:%H:%M}.")
            return redirect("timetable:day")
    except (ValueError, OverflowError):
        error = "Check the selected date and time."
    except s.ScheduleError as exc:
        error = str(exc)
    return render(request, "academy/slots.html", dict(person=person, day=day, after=earliest,
        options=options, error=error, original=original, today=today,
        purpose=purpose, title=Lesson.Purpose(purpose).label))


@require_role("learner")
@require_POST
@transaction.atomic
def cancel(request, pk):
    lesson = get_object_or_404(Lesson, pk=pk, learner__user=request.user, purpose="practice", status="booked")
    now = timezone.now()
    late = lesson.start < now + timedelta(minutes=s.FREE_CANCEL_MINUTES)
    if request.POST.get("version") != lesson.updated_at.isoformat() or (late and not request.POST.get("late")):
        messages.error(request, "The lesson or cancellation cost changed. Check it again.")
    else:
        try:
            s.cancel_lesson(lesson_id=pk, now=now)
            messages.success(request, "Lesson cancelled. Late cancellation used one credit." if late
                             else "Lesson cancelled. One credit is available to book again.")
        except s.ScheduleError as exc:
            messages.error(request, str(exc))
    return redirect("timetable:day")


@require_role("admin")
@require_POST
def recover(request):
    saved = 0
    with transaction.atomic():
        rows = list(Lesson.objects.select_related("learner", "instructor", "vehicle").filter(
            status="needs_reschedule", start__gt=timezone.now(), pk__in=[
                int(k) for k in request.POST.getlist("lesson") if k.isdecimal() and len(k) < 18
            ]).order_by("start", "pk"))
        s.populate_suggestions(rows)
        for row in rows:
            for item in row.suggestions:
                try:
                    s.resolve_disruption(lesson_id=row.pk, vehicle_id=item["vehicle"].pk)
                    saved += 1
                    break
                except s.ScheduleError:
                    continue
            else:
                # A coach on leave can invalidate every car-only replacement.
                start = timezone.localtime(row.start)
                try:
                    options = available(row.learner, start.date(), start.time(), row.purpose, row, limit=1)
                    if options and options[0]["start"] == row.start:
                        s.resolve_disruption(lesson_id=row.pk, vehicle_id=options[0]["car"].pk,
                                             instructor_id=options[0]["coach"].pk)
                        saved += 1
                except s.ScheduleError:
                    continue
    messages.info(request, f"{saved} lessons restored at the same time. Review remaining disruptions below.")
    return redirect("timetable:day")
