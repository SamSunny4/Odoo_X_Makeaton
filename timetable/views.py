from datetime import date, timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.http import HttpResponseBadRequest
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.models import Instructor, Learner, Vehicle
from core.roles import require_role, role_of

from . import services
from .forms import (
    BookingForm,
    CompleteForm,
    LeaveForm,
    MoveForm,
    OutageForm,
    ReleaseForm,
    ResolveForm,
    TestChecklistForm,
)
from .models import (
    ALL_CHECK_FIELDS,
    MANEUVER_CHECK_FIELDS,
    VEHICLE_CHECK_FIELDS,
    InstructorLeave,
    InstructorProfile,
    Lesson,
    TestChecklist,
    VehicleOutage,
    VehicleProfile,
)


def _parse_date(raw):
    if raw:
        try:
            return date.fromisoformat(str(raw))
        except (TypeError, ValueError):
            return None
    return None


def _return_date(request):
    return _parse_date(request.POST.get("return_date")) or timezone.localdate()


def _day_url(day=None):
    url = reverse("timetable:day")
    if day:
        return f"{url}?date={day.isoformat()}"
    return url


def _back_to_day(request):
    return redirect(_day_url(_return_date(request)))


def _flash_form_errors(request, form):
    for field, errors in form.errors.items():
        label = form.fields[field].label if field in form.fields else "Form"
        for error in errors:
            messages.error(request, f"{label}: {error}")


def _int_or_none(raw):
    try:
        return int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


@require_role("admin", "instructor", "learner")
@require_safe
def day(request):
    role = role_of(request.user)
    selected_date = _parse_date(request.GET.get("date")) or timezone.localdate()
    day_start, day_end = services._local_bounds(selected_date)
    now = timezone.now()
    base = Lesson.objects.select_related("learner", "instructor", "vehicle")
    context = {
        "selected_date": selected_date,
        "today": timezone.localdate(),
        "role": role,
        "summary": services.summary(request.user),
    }

    if role == "admin":
        instructor_filter = _int_or_none(request.GET.get("instructor"))
        vehicle_filter = _int_or_none(request.GET.get("vehicle"))
        status_filter = request.GET.get("status") or ""
        if status_filter not in Lesson.Status.values:
            status_filter = ""
        lessons = base
        if instructor_filter:
            lessons = lessons.filter(instructor_id=instructor_filter)
        if vehicle_filter:
            lessons = lessons.filter(vehicle_id=vehicle_filter)
        if status_filter:
            lessons = lessons.filter(status=status_filter)
        context["week"] = _week(lessons, selected_date)
        lessons = lessons.filter(start__gte=day_start, start__lt=day_end)
        unresolved = list(
            base.filter(status=Lesson.Status.NEEDS_RESCHEDULE).order_by("start", "pk")
        )
        services.populate_suggestions(unresolved)
        context["now"] = now
        context["pending_changes"] = base.filter(change_pending=True, status="booked", end__gt=now)
        context.update(
            {
                "lessons": lessons.order_by("start", "pk"),
                "instructors": Instructor.objects.order_by("code"),
                "vehicles": Vehicle.objects.order_by("code"),
                "statuses": Lesson.Status.choices,
                "book_form": BookingForm(initial={"date": selected_date}),
                "leave_form": LeaveForm(initial={"date": selected_date}),
                "outage_form": OutageForm(),
                "unresolved_lessons": unresolved,
                "open_outages": VehicleOutage.objects.filter(
                    ends_at__isnull=True
                ).select_related("vehicle"),
                "leaves_today": InstructorLeave.objects.filter(
                    date=selected_date
                ).select_related("instructor"),
                "filters": {
                    "instructor": instructor_filter,
                    "vehicle": vehicle_filter,
                    "status": status_filter,
                },
            }
        )
        return render(request, "timetable/day.html", context)

    if role == "instructor":
        instructor = Instructor.objects.filter(user=request.user).first()
        if instructor is None:
            raise PermissionDenied
        show_previous = request.GET.get("show_previous") == "1"
        demo_check = request.GET.get("demo_check") == "1"
        week_qs = base.filter(instructor=instructor)
        if not show_previous:
            week_qs = week_qs.filter(end__gt=now)
        context["week"] = _week(
            week_qs,
            selected_date,
            future_only=not show_previous,
            today=context["today"],
        )
        lessons_qs = base.filter(
            instructor=instructor,
            start__gte=day_start,
            start__lt=day_end,
        )
        if not show_previous:
            lessons_qs = lessons_qs.filter(end__gt=now)
        lessons = list(
            lessons_qs.select_related("vehicle__profile", "test_checklist").order_by("start", "pk")
        )
        previous_lessons_count = base.filter(
            instructor=instructor,
            start__gte=day_start,
            start__lt=day_end,
            end__lte=now,
        ).count()
        pending_completion = list(
            base.filter(
                instructor=instructor,
                status=Lesson.Status.BOOKED,
                end__lte=now,
            ).exclude(purpose="test")
            .select_related("vehicle__profile")
            .order_by("start", "pk")
        )
        active_tests = list(
            base.filter(
                instructor=instructor,
                purpose=Lesson.Purpose.TEST,
                status__in=(Lesson.Status.BOOKED, Lesson.Status.COMPLETED),
            )
            .filter(Q(start__lte=now) & (Q(test_checklist__isnull=True) | Q(test_checklist__post_test_submitted_at__isnull=True)))
            .select_related("vehicle__profile", "test_checklist")
            .order_by("start", "pk")
        )
        for test_item in active_tests:
            test_item.check_stage = services.test_check_stage(
                test_item, now=now, demo=demo_check
            )
            test_item.checklist = getattr(test_item, "test_checklist", None)
        day_minutes = sum(
            int((item.end - item.start).total_seconds() // 60)
            for item in lessons
            if item.status in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED)
        )
        active_outage_vehicle_ids = set(
            VehicleOutage.objects.filter(starts_at__lte=now)
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
            .values_list("vehicle_id", flat=True)
        )
        for item in lessons:
            item.vehicle_has_outage = item.vehicle_id in active_outage_vehicle_ids
            item.check_stage = services.test_check_stage(
                item, now=now, demo=demo_check
            )
            item.checklist = getattr(item, "test_checklist", None)

        today = timezone.localdate()
        upcoming_lessons = list(
            base.filter(
                instructor=instructor,
                status__in=services.ACTIVE_STATUSES,
                end__gt=now,
            )
            .exclude(start__gte=day_start, start__lt=day_end)
            .select_related("vehicle__profile")
            .order_by("start", "pk")[:10]
        )
        upcoming_leaves = list(
            InstructorLeave.objects.filter(
                instructor=instructor, date__gte=today
            ).order_by("date")[:10]
        )
        on_leave_selected_day = InstructorLeave.objects.filter(
            instructor=instructor, date=selected_date
        ).exists()
        profile = InstructorProfile.objects.filter(instructor=instructor).first()
        demo_target = None
        if demo_check:
            demo_target = (
                next((item for item in active_tests), None)
                or next((item for item in lessons if item.status in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED)), None)
                or next((item for item in upcoming_lessons if item.status in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED)), None)
            )
        context.update(
            {
                "instructor": instructor,
                "instructor_profile": profile,
                "lessons": lessons,
                "show_previous": show_previous,
                "demo_check": demo_check,
                "demo_target": demo_target,
                "active_tests": active_tests,
                "previous_lessons_count": previous_lessons_count,
                "pending_completion": pending_completion,
                "upcoming_lessons": upcoming_lessons,
                "upcoming_leaves": upcoming_leaves,
                "on_leave_selected_day": on_leave_selected_day,
                "day_minutes": day_minutes,
                "prev_date": selected_date - timedelta(days=1),
                "next_date": selected_date + timedelta(days=1),
                "tomorrow": today + timedelta(days=1),
                "skill_suggestions": (
                    "Cockpit drill",
                    "Clutch control",
                    "Gear changes",
                    "Steering control",
                    "Left turns",
                    "Right turns",
                    "Traffic signals",
                    "Reverse parking",
                    "Hill start",
                    "Narrow lane driving",
                    "Mock test route",
                ),
                "now": now,
            }
        )
        return render(request, "timetable/instructor_day.html", context)

    learner = Learner.objects.filter(user=request.user).first()
    if learner is None:
        context.update({"lessons": Lesson.objects.none(), "upcoming": [], "has_learner": False})
        return render(request, "timetable/learner_day.html", context)
    calendar = bool(request.GET.get("date"))
    if learner.stage == Learner.Stage.ENROLLED and calendar:
        context["week"] = _week(base.filter(learner=learner), selected_date)
    lessons = base.filter(
        learner=learner,
        start__gte=day_start,
        start__lt=day_end,
    ).order_by("start", "pk")
    upcoming = (
        base.filter(
            learner=learner,
            status__in=services.ACTIVE_STATUSES,
            end__gt=now,
        )
        .order_by("start", "pk")
    )
    cancellation_window = timedelta(minutes=services.FREE_CANCEL_MINUTES)
    displayed = lessons if calendar else upcoming
    for lesson in displayed:
        lesson.free_until = lesson.start - cancellation_window
    context.update(now=now, cutoff=now + cancellation_window)
    context["pending_changes"] = base.filter(
        learner=learner, change_pending=True, status="booked", end__gt=now
    )
    summary = context["summary"]
    unused = None
    if summary["available"] is not None and summary["reserved"] is not None:
        unused = summary["available"] + summary["reserved"]
    context.update(
        {
            "learner": learner,
            "lessons": lessons,
            "upcoming": upcoming,
            "has_learner": True,
            "unused": unused,
        }
    )
    return render(request, "timetable/learner_day.html", context)


@require_role("learner")
@require_POST
def acknowledge(request, lesson_id):
    try:
        version = parse_datetime(request.POST.get("version", ""))
    except ValueError:
        version = None
    if version and timezone.is_aware(version):
        Lesson.objects.filter(
            pk=lesson_id, learner__user=request.user, status="booked",
            change_pending=True, updated_at=version,
        ).update(change_pending=False)
    return redirect("timetable:day")


def _week(lessons, selected, *, future_only=False, today=None):
    monday = selected - timedelta(days=selected.weekday())
    all_days = [monday + timedelta(days=i) for i in range(7)]
    days = (
        [day for day in all_days if today is None or day >= today]
        if future_only
        else all_days
    )
    if not days:
        days = all_days
    day_index = {day: idx for idx, day in enumerate(days)}
    start, _ = services._local_bounds(days[0])
    _, end = services._local_bounds(days[-1])
    rows = {}
    for lesson in lessons.filter(start__gte=start, start__lt=end).order_by("start", "pk"):
        local = timezone.localtime(lesson.start)
        idx = day_index.get(local.date())
        if idx is None:
            continue
        slots = rows.setdefault(local.time(), [[] for _ in days])
        slots[idx].append(lesson)
    paired_rows = [
        (clock, list(zip(days, cells)))
        for clock, cells in sorted(rows.items())
    ]
    return {
        "days": days,
        "previous": selected - timedelta(days=7),
        "next": selected + timedelta(days=7),
        "rows": paired_rows,
        "has_past_days": future_only and (today is not None and all_days[0] < today),
        "future_only": future_only,
    }


@require_role("admin", "instructor", "learner")
@require_safe
def history(request, learner_id):
    role = role_of(request.user)
    if role == "admin":
        learner = get_object_or_404(Learner, pk=learner_id)
    elif role == "learner":
        learner = get_object_or_404(Learner, pk=learner_id, user=request.user)
    else:
        instructor = Instructor.objects.filter(user=request.user).first()
        if instructor is None:
            raise PermissionDenied
        learner = get_object_or_404(Learner, pk=learner_id)
        assigned = Lesson.objects.filter(
            learner=learner,
            instructor=instructor,
            status__in=services.ACTIVE_STATUSES,
        ).exists()
        if not assigned:
            raise PermissionDenied
    lessons = (
        Lesson.objects.filter(learner=learner, status=Lesson.Status.COMPLETED).exclude(purpose="test")
        .select_related("instructor", "vehicle")
        .order_by("-start", "-pk")
    )
    context = {"learner": learner, "lessons": lessons, "role": role}
    if role == "learner":
        from academy.learning import progress
        context.update(progress(learner))
        if learner.stage == Learner.Stage.ENROLLED:
            context["credits"] = services.credit_breakdown(learner, completed=context["completed"])
    return render(request, "timetable/history.html", context)


@require_role("admin")
@require_POST
def book(request):
    form = BookingForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _back_to_day(request)
    data = form.cleaned_data
    try:
        lesson = services.create_lesson(
            learner_id=data["learner"].pk,
            instructor_id=data["instructor"].pk,
            vehicle_id=data["vehicle"].pk,
            date=data["date"],
            start_time=data["start_time"],
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        local = timezone.localtime(lesson.start)
        messages.success(request, f"Lesson booked for {local:%Y-%m-%d %H:%M}.")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def move(request, lesson_id):
    form = MoveForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _back_to_day(request)
    data = form.cleaned_data
    try:
        services.move_lesson(
            lesson_id=lesson_id,
            instructor_id=data["instructor"].pk,
            vehicle_id=data["vehicle"].pk,
            date=data["date"],
            start_time=data["start_time"],
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Lesson updated.")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def cancel(request, lesson_id):
    try:
        lesson = services.cancel_lesson(lesson_id=lesson_id, school=False)
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Lesson marked {lesson.get_status_display().lower()}.")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def release(request, lesson_id):
    form = ReleaseForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _back_to_day(request)
    try:
        services.cancel_lesson(
            lesson_id=lesson_id,
            school=True,
            reason=form.cleaned_data["reason"],
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Lesson released without charging the learner.")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def resolve(request, lesson_id):
    form = ResolveForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _back_to_day(request)
    data = form.cleaned_data
    try:
        services.resolve_disruption(
            date=data["date"], start_time=data["start_time"],
            lesson_id=lesson_id,
            vehicle_id=data["vehicle"].pk,
            instructor_id=data["instructor"].pk,
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Lesson reassigned and confirmed.")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def leave(request):
    form = LeaveForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _back_to_day(request)
    data = form.cleaned_data
    try:
        _leave, _created, impacted = services.mark_instructor_leave(
            instructor_id=data["instructor"].pk,
            date=data["date"],
            reason=data["reason"],
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"{impacted and len(impacted) or 0} booking(s) flagged for reassignment.",
        )
    return _back_to_day(request)


@require_role("admin")
@require_POST
def outage(request):
    form = OutageForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _back_to_day(request)
    data = form.cleaned_data
    try:
        _outage, created, impacted = services.mark_vehicle_unavailable(
            vehicle_id=data["vehicle"].pk,
            ends_at=data["ends_at"],
            reason=data["reason"],
            reported_by=request.user,
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        prefix = "Vehicle marked unavailable" if created else "Vehicle already unavailable"
        messages.success(
            request,
            f"{prefix}; {len(impacted)} booking(s) need reassignment.",
        )
    return _back_to_day(request)


@require_role("admin")
@require_POST
def close_outage(request, outage_id):
    try:
        outage_record = services.close_outage(outage_id=outage_id)
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"{outage_record.vehicle.code} outage closed. Unresolved lessons stay open.",
        )
    return _back_to_day(request)


@require_role("instructor")
@require_POST
def breakdown(request, lesson_id):
    try:
        outage_record, created, impacted = services.report_breakdown(
            user=request.user,
            lesson_id=lesson_id,
            reason=request.POST.get("reason", ""),
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        prefix = "Breakdown recorded" if created else "Breakdown already recorded"
        messages.success(
            request,
            f"{prefix} for {outage_record.vehicle.code}; "
            f"{len(impacted)} booking(s) need reassignment.",
        )
    return _back_to_day(request)


@require_role("instructor")
@require_POST
def complete(request, lesson_id):
    form = CompleteForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _back_to_day(request)
    data = form.cleaned_data
    try:
        services.complete_lesson(
            lesson_id=lesson_id,
            user=request.user,
            skill=data["skill"],
            rating=data["rating"],
            note=data["note"],
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Lesson completed and progress saved.")
    return _back_to_day(request)


def _checklist_initial(checklist, profile):
    initial = {
        "odometer_after_km": (
            checklist.odometer_after_km
            if checklist and checklist.odometer_after_km is not None
            else (profile.odometer_km if profile else 0)
        ),
    }
    if checklist:
        for field_name, _label in ALL_CHECK_FIELDS:
            initial[field_name] = getattr(checklist, field_name)
        initial["notes"] = checklist.notes
        initial["has_issue"] = checklist.has_issue
        initial["issue_note"] = checklist.issue_note
        initial["mark_outage"] = bool(checklist.outage_id)
    return initial


def _checklist_url(lesson_id, *, demo=False, return_date=None):
    params = []
    if demo:
        params.append("demo=1")
    if return_date:
        params.append(f"date={return_date.isoformat()}")
    url = reverse("timetable:test_check", args=[lesson_id])
    return f"{url}?{'&'.join(params)}" if params else url


@require_role("instructor")
@require_http_methods(["GET", "POST"])
def test_check(request, lesson_id):
    if request.FILES:
        return HttpResponseBadRequest("File uploads are disabled.")
    instructor = Instructor.objects.filter(user=request.user).first()
    if instructor is None:
        raise PermissionDenied
    lesson = get_object_or_404(
        Lesson.objects.select_related("learner", "instructor", "vehicle", "vehicle__profile"),
        pk=lesson_id,
    )
    if lesson.instructor_id != instructor.pk:
        raise PermissionDenied

    now = timezone.now()
    demo = request.GET.get("demo") == "1" or request.POST.get("demo") == "1"
    return_date = (
        _parse_date(request.GET.get("date"))
        or _parse_date(request.POST.get("return_date"))
        or timezone.localdate(lesson.start)
    )
    stage = services.test_check_stage(lesson, now=now, demo=demo)
    profile = VehicleProfile.objects.filter(vehicle=lesson.vehicle).first()
    checklist = TestChecklist.objects.filter(lesson=lesson).select_related("outage").first()

    if request.method == "POST":
        action = request.POST.get("action", "notes")
        form = TestChecklistForm(request.POST)
        if not form.is_valid():
            _flash_form_errors(request, form)
        else:
            try:
                checklist, outage, impacted = services.save_test_checklist(
                    lesson_id=lesson.pk,
                    user=request.user,
                    data=form.cleaned_data,
                    action=action,
                    demo=demo,
                    now=now,
                )
            except services.ScheduleError as exc:
                messages.error(request, str(exc))
            else:
                if action == "notes":
                    messages.success(request, "Test checklist and notes saved.")
                else:
                    msg = f"Post-test odometer updated to {checklist.odometer_after_km:,} km."
                    if outage is not None:
                        msg += f" Vehicle marked out of service; {len(impacted)} booking(s) flagged for reassignment."
                    elif checklist.has_issue:
                        msg += " Vehicle issue logged for the office."
                    messages.success(request, msg)
                return redirect(_checklist_url(lesson.pk, demo=demo, return_date=return_date))
    else:
        form = TestChecklistForm(initial=_checklist_initial(checklist, profile))

    vehicle_fields = [form[name] for name, _label in VEHICLE_CHECK_FIELDS]
    maneuver_fields = [form[name] for name, _label in MANEUVER_CHECK_FIELDS]
    back_url = _day_url(return_date)
    if demo:
        back_url += ("&" if "?" in back_url else "?") + "demo_check=1"
    context = {
        "lesson": lesson,
        "profile": profile,
        "checklist": checklist,
        "stage": stage,
        "demo": demo,
        "form": form,
        "vehicle_fields": vehicle_fields,
        "maneuver_fields": maneuver_fields,
        "return_date": return_date,
        "back_url": back_url,
        "demo_url": _checklist_url(lesson.pk, demo=True, return_date=return_date),
        "live_url": _checklist_url(lesson.pk, demo=False, return_date=return_date),
        "current_odometer": profile.odometer_km if profile else 0,
        "now": now,
    }
    return render(request, "timetable/test_check.html", context)
