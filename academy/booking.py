from collections import Counter
from datetime import time, timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from office.pricing import free_cancel_hours
from core.models import Learner, Instructor, Vehicle
from core.roles import require_role, role_of
from timetable import services as s, weather
from timetable.models import InstructorBlock, Lesson, InstructorLeave, VehicleOutage


def profile(request, pk):
    records = Learner.objects.all()
    if role_of(request.user) != "admin":
        records = records.filter(user=request.user)
    return get_object_or_404(records, pk=pk)


def available(learner, day, earliest, purpose, original=None, limit=3, *, preferred_id=None,
              car_id=None, recovery=False, now=None, excluded_coach=None, require_login=True,
              enrolment=None):
    enrolment_exit = (
        enrolment.course_exit
        if (enrolment is not None and not enrolment.is_primary)
        else learner.course_exit
    )
    if learner.course_exit == Learner.Exit.WITHDRAWN or enrolment_exit == Learner.Exit.WITHDRAWN:
        raise s.ScheduleError("This learner has withdrawn.")
    if enrolment_exit == Learner.Exit.COMPLETED and purpose == "practice":
        raise s.ScheduleError("This course is closed. Add an extra lesson or reopen before booking.")
    course = s._course_for(learner, enrolment=enrolment)
    kind = course["kind"]
    now = now or timezone.now()
    if purpose == "test":
        s.check_test_date(learner, day, course_code=enrolment.course_code if enrolment and not enrolment.is_primary else None)
    if original and original.purpose != purpose:
        raise s.ScheduleError("Refresh the original booking.")
    if not original and purpose == "practice" and learner.stage != "enrolled":
        raise s.ScheduleError("Enrol the learner before scheduling paid lessons.")
    if not original and purpose == "practice" and s._credit_totals(learner, enrolment=enrolment)["available"] <= 0:
        raise s.ScheduleError("All credits are used or reserved. Ask the office about another lesson.")
    if not original and purpose != "practice" and Lesson.objects.filter(
        learner=learner, purpose=purpose, status__in=s.ACTIVE_STATUSES
    ).exists():
        raise s.ScheduleError("An active reservation already exists.")
    lower, upper = s._local_bounds(day)
    absent = InstructorLeave.objects.filter(date=day).values("instructor_id")
    coaches = [i for i in Instructor.objects.select_related("profile", "user").exclude(pk__in=absent)
               if i.pk != excluded_coach and not s.instructor_issue(i, kind, day, require_login=require_login)]
    blocks = list(InstructorBlock.objects.filter(starts_at__lt=upper).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=lower)))
    cars = [v for v in Vehicle.objects.filter(kind=kind).select_related("profile")
            if not s.vehicle_issue(v, day)]
    outages = list(VehicleOutage.objects.filter(starts_at__lt=upper)
                   .exclude(ends_at__lte=lower))
    active = Lesson.objects.filter(status__in=s.ACTIVE_STATUSES).filter(
        Q(start__gte=lower, start__lt=upper)
        | Q(change_pending=True, proposed_start__gte=lower, proposed_start__lt=upper)
    )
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

    def saved_match(coach):
        return (coach.code.lower() in prefer or coach.name.lower() in prefer or
                (("woman" in prefer or "female" in prefer) and coach.profile.woman_instructor))

    coaches.sort(key=lambda i: (i.pk != preferred_id,
                                recovery and original and i.pk != original.instructor_id,
                                not saved_match(i), -usual[i.pk], i.code))
    result = []
    alternatives = []
    start = max(s._aware(day, earliest), s._aware(day, s.SCHOOL_OPEN))
    duration = timedelta(minutes=course["minutes"])
    while start + duration <= s._aware(day, s.SCHOOL_CLOSE):
        end = start + duration
        pickup = start - timedelta(minutes=learner.pickup_minutes)
        blocked_learners, blocked_coaches, blocked_cars = set(), set(), set()
        for r in rows:
            buf = timedelta(minutes=r.learner.pickup_minutes)
            if pickup < r.end and r.start - buf < end:
                blocked_learners.add(r.learner_id)
                blocked_coaches.add(r.instructor_id)
                blocked_cars.add(r.vehicle_id)
            if r.has_proposal and pickup < r.proposed_end and r.proposed_start - buf < end:
                blocked_learners.add(r.learner_id)
                blocked_coaches.add(r.proposed_instructor_id or r.instructor_id)
                blocked_cars.add(r.proposed_vehicle_id or r.vehicle_id)
        if start > now and (not recovery or pickup > now) and learner.pk not in blocked_learners:
            free_staff = [i for i in coaches if s._aware(day, i.shift_start) <= pickup
                          and end <= s._aware(day, i.shift_end)
                          and i.pk not in blocked_coaches
                          and not any(b.instructor_id == i.pk and b.starts_at < end and
                                      (not b.ends_at or b.ends_at > pickup) for b in blocks)]
            free_cars = [v for v in cars if v.pk not in blocked_cars
                         and not any(o.vehicle_id == v.pk and o.starts_at < end and
                                     (not o.ends_at or o.ends_at > pickup) for o in outages)]
            if free_staff and free_cars:
                coach = free_staff[0]
                car = min(free_cars, key=lambda v: (v.pk != car_id, -familiar[v.pk], minutes[v.pk],
                                                     v.profile.daily_cost_paise, v.code))
                # A later shift may still have room with the requested instructor.
                fallback = preferred_id is not None and coach.pk != preferred_id
                target = alternatives if fallback else result
                if purpose == "test" or len(target) < limit:
                    target.append(dict(start=start, end=end, coach=coach, car=car,
                                       previous=familiar[car.pk], minutes=minutes[car.pk],
                                       matched=not fallback if preferred_id else saved_match(coach)))
                if purpose != "test" and len(result) == limit:
                    break
        start += timedelta(minutes=15)
    if recovery:
        return sorted(result + alternatives, key=lambda slot: slot["start"])
    if purpose == "test":
        # Compare the whole day before suggesting a different car or instructor.
        def priority(slot):
            return (
                slot["car"].pk != car_id,
                not slot["previous"],
                preferred_id is not None and not slot["matched"],
                -slot["previous"],
            )
        ranked = sorted(result + alternatives, key=priority)
        if ranked:
            best = priority(ranked[0])
            return [slot for slot in ranked if priority(slot) == best][:limit]
    return result or alternatives


@require_role("learner")
@require_POST
def save_instructor(request):
    person = get_object_or_404(Learner, user=request.user)
    selection = request.POST.get("coach")
    if selection == "__keep__":
        messages.info(request, "Current instructor preference kept.")
        return redirect("office:detail", person.pk)
    coach = next((i for i in s.instructor_choices(person) if str(i.pk) == selection), None)
    if selection != "" and coach is None:
        messages.error(request, "Choose an instructor from the list.")
    else:
        person.preferred_instructor = coach
        person.save(update_fields=["preferred_instructor"])
        messages.success(request, "Preferred instructor saved." if coach else "Instructor preference cleared.")
    return redirect("office:detail", person.pk)


@require_role("admin", "learner")
@require_http_methods(["GET", "POST"])
def slots(request, pk):
    from core.models import CourseEnrolment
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
    enrolments = list(CourseEnrolment.objects.filter(learner=person).order_by("-is_primary", "enrolled_at", "pk")) if person.stage == "enrolled" else []
    selected_enrolment = None
    if original:
        selected_enrolment = original.enrolment
    elif data.get("enrolment"):
        selected_enrolment = next((e for e in enrolments if str(e.pk) == data["enrolment"]), None)
    elif data.get("course"):
        selected_enrolment = next((e for e in enrolments if e.course_code == data["course"]), None)
    elif purpose == "test":
        selected_enrolment = next((e for e in enrolments if e.course_code == "plus"), None)
    elif enrolments:
        selected_enrolment = next((e for e in enrolments if not e.course_exit), enrolments[0])
    if not original and (data.get("enrolment") or data.get("course")) and selected_enrolment is None:
        if data.get("enrolment") or data.get("course") != person.course_code:
            raise PermissionDenied
    active_course_code = selected_enrolment.course_code if selected_enrolment else person.course_code
    has_plus = active_course_code == "plus" and not (
        selected_enrolment.course_exit if selected_enrolment and not selected_enrolment.is_primary else person.course_exit
    )
    if purpose not in Lesson.Purpose.values or (not admin and (
        purpose not in ("practice", "test") or person.stage != "enrolled" or
        (purpose == "test" and (not has_plus or person.course_exit == Learner.Exit.WITHDRAWN)) or
        (original and original.status != "booked")
    )):
        raise PermissionDenied
    default = today + timedelta(days=1)
    readiness = None
    familiar_cars = []
    test_car = fixed_date = None
    if purpose == "test":
        from academy.lesson_card import build_lesson_card
        readiness = build_lesson_card(person, course_code="plus")["readiness"]
        familiar_cars = list(Vehicle.objects.filter(
            kind="car", lessons__learner=person, lessons__purpose="practice", lessons__status="completed"
        ).annotate(practices=Count("lessons")).order_by("-practices", "code"))
        test_car = next((v for v in familiar_cars if str(v.pk) == data.get("car")), None)
        record = getattr(person, "licence_record", None)
        if record and record.ll_issue_date:
            if not admin and record.test_result == "pending" and record.test_date and record.test_date >= today:
                fixed_date = record.test_date
            default = fixed_date or max(default, record.test_date or record.ll_issue_date + timedelta(days=30))
            if default < today:
                default = today + timedelta(days=1)
    if original:
        default = max(today, timezone.localdate(original.start))
    morning = person.preferred_time.lower()
    earliest = time(13 if "after" in morning else 16 if "even" in morning else 6)
    if purpose == "test":
        earliest = timezone.localtime(original.start).time() if original else s.SCHOOL_OPEN
    day = default
    options = []
    error = ""
    instructors = []
    preferred = None
    selection = ""
    instructors = s.instructor_choices(person, course_code=active_course_code)
    selection = data.get("coach", str(person.preferred_instructor_id or ""))
    preferred = next((i for i in instructors if str(i.pk) == selection), None)
    if preferred is None and selection and selection == str(person.preferred_instructor_id):
        preferred = person.preferred_instructor
        instructors.append(preferred)
    try:
        if data.get("day"):
            day = today.fromisoformat(data["day"])
        if fixed_date and day != fixed_date:
            raise s.ScheduleError("Use your recorded test date. Contact the office to change it.")
        if purpose == "test" and data.get("car") and not test_car:
            raise s.ScheduleError("Choose a car from your practice history.")
        if not today <= day <= today + timedelta(days=365):
            raise s.ScheduleError("Choose a date within the next year.")
        if data.get("after"):
            earliest = time.fromisoformat(data["after"])
        if original and original.status == "booked" and original.change_pending and not admin:
            raise s.ScheduleError("Respond to the pending offer on your schedule first.")
        if original and original.status == "booked" and original.start <= timezone.now():
            raise s.ScheduleError("This lesson has already started.")
        if not admin and original and original.start < timezone.now() + timedelta(hours=free_cancel_hours()):
            raise s.ScheduleError("Inside the free cancellation window, contact the office to change a lesson.")
        if selection and not preferred:
            raise s.ScheduleError("That instructor is no longer listed. Choose another instructor or any available instructor.")
        options = available(person, day, earliest, purpose, original,
                            preferred_id=preferred.pk if preferred else None,
                            car_id=test_car.pk if test_car else None,
                            enrolment=selected_enrolment)
        if request.method == "POST":
            selected = next((o for o in options if
                f"{o['start']:%H%M}-{o['coach'].pk}-{o['car'].pk}" == request.POST.get("choice")), None)
            if not selected:
                raise s.ScheduleError("This option changed. Choose a current time below.")
            if readiness and not readiness["ready"] and not admin and request.POST.get("ack_readiness") != "yes":
                raise s.ScheduleError("Review and acknowledge the unfinished items before reserving a test car.")
            args = dict(instructor_id=selected["coach"].pk, vehicle_id=selected["car"].pk,
                        date=day, start_time=selected["start"].time())
            with transaction.atomic():
                if purpose == "test" and not admin:
                    current_person = profile(request, pk)
                    current_record = getattr(current_person, "licence_record", None)
                    if current_person.course_exit == Learner.Exit.WITHDRAWN or (current_record and current_record.test_result == "pending"
                            and current_record.test_date and current_record.test_date != day):
                        raise s.ScheduleError("Your test details changed. Check your learner record.")
                if original:
                    current = get_object_or_404(Lesson, pk=original.pk, learner=person)
                    if current.status != original.status or current.updated_at.isoformat() != request.POST.get("version"):
                        raise s.ScheduleError("The original lesson changed. Refresh the schedule.")
                    apply_now = admin and current.status == "booked" and request.POST.get("apply_now") == "yes"
                    action = s.move_lesson if current.status == "booked" else s.resolve_disruption
                    extra = {"propose": not apply_now, "confirmed": apply_now} if admin and current.status == "booked" else {}
                    updated = action(
                        lesson_id=current.pk,
                        actor=request.user,
                        expected_version=request.POST.get("version"),
                        require_login=True,
                        **extra,
                        **args,
                    )
                    if not admin:
                        Lesson.objects.filter(pk=updated.pk).update(change_pending=False, recovery_due=None)
                else:
                    updated = s.create_lesson(
                        learner_id=person.pk, purpose=purpose, require_login=True,
                        enrolment_id=selected_enrolment.pk if selected_enrolment else None,
                        **args,
                    )
                if not admin and purpose == "practice" and preferred and "coach" in data:
                    # Remember the learner's selection, even when they book a substitute.
                    person.preferred_instructor = preferred
                    person.save(update_fields=["preferred_instructor"])
            if admin and original and original.status == "booked" and request.POST.get("apply_now") != "yes":
                messages.success(
                    request,
                    f"Move proposed with {selected['coach'].name} · {selected['car'].code} for {day:%d %b %Y} at {selected['start']:%H:%M}. Original booking stays confirmed until the learner accepts.",
                )
            else:
                messages.success(request, f"{selected['coach'].name} · {selected['car'].code} confirmed for {day:%d %b %Y} at {selected['start']:%H:%M}.")
            if admin:
                return redirect(f"{reverse('timetable:day')}?date={day.isoformat()}&booked={updated.pk}")
            return redirect("timetable:day")
    except (ValueError, OverflowError):
        error = "Check the selected date and time."
    except s.ScheduleError as exc:
        error = str(exc)
    return render(request, "academy/slots.html", dict(person=person, day=day, after=earliest,
        options=options, error=error, original=original, today=today,
        enrolments=enrolments, selected_enrolment=selected_enrolment,
        active_course_code=active_course_code,
        active_course_label=s._course_for(person, enrolment=selected_enrolment)["label"],
        instructors=instructors, preferred=preferred,
        familiar_cars=familiar_cars, test_car=test_car, fixed_date=fixed_date,
        different_car=bool(test_car and options and options[0]["car"].pk != test_car.pk),
        fallback=bool(preferred and options and not options[0]["matched"]),
        readiness=readiness,
        purpose=purpose, title=Lesson.Purpose(purpose).label))


@require_role("learner")
@require_POST
@transaction.atomic
def cancel(request, pk):
    lesson = get_object_or_404(Lesson, pk=pk, learner__user=request.user, purpose="practice", status="booked")
    if lesson.has_proposal:
        messages.error(request, "Decline the proposed move first before cancelling your confirmed booking.")
        return redirect("timetable:day")
    now = timezone.now()
    weather.apply_forecast([lesson], now)
    late = (not lesson.change_pending and not getattr(lesson, "weather_hold", False)
            and lesson.start < now + timedelta(hours=free_cancel_hours()))
    if request.POST.get("version") != lesson.updated_at.isoformat() or (late and not request.POST.get("late")):
        messages.error(request, "The lesson or cancellation cost changed. Check it again.")
    else:
        try:
            result = s.cancel_lesson(lesson_id=pk, now=now, actor=request.user,
                                     school=getattr(lesson, "weather_hold", False), reason="Weather hold")
            messages.success(request, "Lesson cancelled. Late cancellation used one credit." if result.status == "late_cancelled"
                             else "Lesson cancelled. One credit is available to book again.")
        except s.ScheduleError as exc:
            messages.error(request, str(exc))
    return redirect("timetable:day")


@require_role("admin")
@require_POST
def recover(request):
    from timetable import recovery
    from datetime import date

    ids = [int(k) for k in request.POST.getlist("lesson") if k.isdecimal() and len(k) < 18]
    rows = Lesson.objects.filter(pk__in=ids, status="needs_reschedule")
    try:
        day = date.fromisoformat(request.POST.get("day", ""))
    except ValueError:
        day = rows.first().start if len(ids) == 1 and rows.exists() else None
        day = timezone.localdate(day) if day else None
    if not day:
        messages.error(request, "Select a recovery day.")
        return redirect("timetable:day")
    saved = recovery.retry(rows.filter(start__date=day).values_list("pk", flat=True), actor=request.user)
    messages.info(request, f"{saved} replacements offered. Review remaining disruptions below.")
    return redirect(reverse("timetable:day") + f"?date={day}#unresolved")
