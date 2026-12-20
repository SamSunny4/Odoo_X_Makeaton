from datetime import date, timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.http import HttpResponseBadRequest
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.models import Instructor, Learner, Vehicle
from core.roles import require_role, role_of

from . import recovery, services, weather
from .models import ContactAttempt, InstructorBlock, ScheduleEvent, WaitEntry
from django.db.models import Count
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
    LeaveRequest,
    Lesson,
    TestChecklist,
    VehicleOutage,
    VehicleProfile,
    WeatherOverride,
)


SKILL_SUGGESTIONS = (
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


def _require_version(request):
    return request.POST.get("version") or ""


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
        "free_cancel_hours": services.free_cancel_hours(),
    }

    if role == "admin":
        context["pending_leave_count"] = LeaveRequest.objects.filter(
            status="pending", date__gte=context["today"]
        ).count()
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
            base.filter(status=Lesson.Status.NEEDS_RESCHEDULE, start__date=selected_date).order_by("start", "pk")
        )
        services.populate_suggestions(unresolved)
        context["now"] = now
        context["events"] = ScheduleEvent.objects.select_related("lesson__learner", "actor")[:30]
        context["urgent"] = now + timedelta(hours=2)
        context["other_days"] = (base.filter(status="needs_reschedule").exclude(start__date=selected_date)
                                 .values_list("start__date", flat=True).order_by("start__date").distinct())
        context["repeat_absences"] = (ScheduleEvent.objects.filter(
            at__gte=now - timedelta(days=30), instructor__isnull=False
        ).filter(Q(action="Instructor absent or late") | Q(action__endswith="on leave"))
            .values("instructor__name", "instructor__code").annotate(total=Count("lesson", distinct=True))
            .filter(total__gte=2))
        pending_changes = list(
            base.filter(change_pending=True, status="booked", end__gt=now)
            .select_related("proposed_instructor", "proposed_vehicle", "learner__user")
            .prefetch_related("contact_attempts")
        )
        for item in pending_changes:
            attempts = list(item.contact_attempts.all())
            item.contact_total = len(attempts)
            item.contact_reached = sum(1 for a in attempts if a.reached)
        context["pending_changes"] = pending_changes
        context["overdue_outcomes"] = base.filter(
            status=Lesson.Status.BOOKED, change_pending=False
        ).filter(
            Q(outcome_review_needed=True) | Q(end__lte=now - timedelta(hours=2))
        ).order_by("start", "pk")
        context["active_blocks"] = InstructorBlock.objects.filter(
            Q(ends_at__isnull=True) | Q(ends_at__gt=now)
        ).select_related("instructor")
        context["skill_suggestions"] = SKILL_SUGGESTIONS
        context.update(
            {
                "lessons": lessons.order_by("start", "pk"),
                "instructors": Instructor.objects.select_related("profile", "user").order_by("code"),
                "vehicles": Vehicle.objects.select_related("profile").order_by("code"),
                "statuses": Lesson.Status.choices,
                "book_form": BookingForm(initial={"date": selected_date}),
                "leave_form": LeaveForm(initial={"date": selected_date}),
                "outage_form": OutageForm(),
                "unresolved_lessons": unresolved,
                "open_outages": VehicleOutage.objects.filter(
                    Q(ends_at__isnull=True) | Q(ends_at__gt=now)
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
        context["weather"] = weather.apply_forecast(context["lessons"], now)
        return render(request, "timetable/day.html", context)

    if role == "instructor":
        instructor = Instructor.objects.filter(user=request.user).first()
        if instructor is None:
            raise PermissionDenied
        today = context["today"]
        show_previous = request.GET.get("show_previous") == "1" or selected_date < today
        demo_check = request.GET.get("demo_check") == "1"
        assigned = base.filter(instructor=instructor)
        week = _week(
            assigned.select_related("vehicle__profile", "test_checklist", "training_draft"),
            selected_date,
        )
        context["skill_suggestions"] = SKILL_SUGGESTIONS
        context["week"] = week
        day_lessons = week["by_day"][selected_date]
        previous_lessons_count = sum(item.end <= now for item in day_lessons)
        lessons = [item for item in day_lessons if show_previous or item.end > now]
        pending, tests = services.instructor_tasks(instructor, now)
        history_ids = set(
            assigned.filter(
                status__in=services.ACTIVE_STATUSES,
                learner_id__in=[item.learner_id for item in lessons],
            ).values_list("learner_id", flat=True)
        )
        day_minutes = sum(
            int((item.end - item.start).total_seconds() // 60)
            for item in day_lessons
            if item.status in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED)
        )
        active_outage_vehicle_ids = set(
            VehicleOutage.objects.filter(starts_at__lte=now)
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
            .values_list("vehicle_id", flat=True)
        )
        for item in lessons:
            item.can_view_history = item.learner_id in history_ids
            item.vehicle_has_outage = item.vehicle_id in active_outage_vehicle_ids
            item.check_stage = services.test_check_stage(
                item, now=now, demo=demo_check
            )
            item.checklist = getattr(item, "test_checklist", None)

        upcoming_lessons = list(
            assigned.filter(
                status__in=services.ACTIVE_STATUSES,
                end__gt=now,
            )
            .exclude(start__gte=day_start, start__lt=day_end)
            .order_by("start", "pk")[:10]
        )
        upcoming_leaves = list(
            InstructorLeave.objects.filter(
                instructor=instructor, date__gte=today
            ).order_by("date")
        )
        on_leave_selected_day = InstructorLeave.objects.filter(
            instructor=instructor, date=selected_date
        ).exists()
        demo_target = None
        if demo_check:
            demo_target = (
                tests.first()
                or next((item for item in lessons if item.status in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED)), None)
                or next((item for item in upcoming_lessons if item.status in (Lesson.Status.BOOKED, Lesson.Status.COMPLETED)), None)
            )
        context.update(
            {
                "instructor": instructor,
                "lessons": lessons,
                "show_previous": show_previous,
                "demo_check": demo_check,
                "demo_target": demo_target,
                "test_count": tests.count(),
                "previous_lessons_count": previous_lessons_count,
                "pending_count": pending.count(),
                "upcoming_lessons": upcoming_lessons,
                "upcoming_leaves": upcoming_leaves,
                "pending_leave_count": LeaveRequest.objects.filter(
                    instructor=instructor, date__gte=today, status="pending"
                ).count(),
                "on_leave_selected_day": on_leave_selected_day,
                "day_minutes": day_minutes,
                "now": now,
            }
        )
        context["weather"] = weather.apply_forecast(lessons, now)
        return render(request, "timetable/instructor_day.html", context)

    learner = Learner.objects.filter(user=request.user).first()
    if learner is None:
        context.update({"lessons": Lesson.objects.none(), "upcoming": [], "has_learner": False})
        return render(request, "timetable/learner_day.html", context)
    from office.services import learner_enrolments
    active_courses = [row for row in learner_enrolments(learner) if not row["course_exit"]]
    context["active_courses"] = active_courses
    context["can_book_test"] = any(row["course_code"] == "plus" for row in active_courses)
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
    cancellation_window = timedelta(hours=context["free_cancel_hours"])
    displayed = lessons if calendar else upcoming
    context["weather"] = weather.apply_forecast(displayed, now)
    for lesson in displayed:
        lesson.free_until = lesson.start - cancellation_window
    context.update(now=now, cutoff=now + cancellation_window)
    context["pending_changes"] = base.filter(
        learner=learner, change_pending=True, status="booked", end__gt=now
    )
    context["waits"] = WaitEntry.objects.filter(learner=learner, day__gte=context["today"])
    context["events"] = ScheduleEvent.objects.filter(lesson__learner=learner).select_related("lesson")[:10]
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


@require_role("learner", "admin")
@require_POST
def acknowledge(request, lesson_id):
    try:
        version = parse_datetime(request.POST.get("version", ""))
    except ValueError:
        version = None
    try:
        if not version or not timezone.is_aware(version):
            raise services.ScheduleError("Please refresh your schedule.")
        if role_of(request.user) == "admin":
            if not request.POST.get("phone_consent"):
                raise services.ScheduleError("Record the learner's reply by phone first.")
            learner = get_object_or_404(Learner, lessons__pk=lesson_id)
        else:
            learner = get_object_or_404(Learner, user=request.user)
        messages.info(request, recovery.respond(lesson_id, learner, version,
                     request.POST.get("decision"), request.user))
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    return redirect("timetable:day")


@require_role("admin")
@require_POST
def log_contact(request, lesson_id):
    lesson = get_object_or_404(Lesson, pk=lesson_id, change_pending=True, status="booked")
    note = (request.POST.get("note") or "").strip()
    try:
        clean_note = services._clean_text(note, field_name="contact note", max_length=200, required=False)
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        ContactAttempt.objects.create(
            lesson=lesson,
            actor=request.user,
            reached=request.POST.get("reached") == "yes",
            note=clean_note,
        )
        messages.success(request, "Call attempt logged.")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def resolve_outcome(request, lesson_id):
    try:
        services.resolve_lesson_outcome(
            lesson_id=lesson_id,
            outcome=request.POST.get("outcome", ""),
            actor=request.user,
            skill=request.POST.get("skill", ""),
            rating=request.POST.get("rating"),
            note=request.POST.get("note", ""),
            expected_version=_require_version(request),
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Lesson outcome recorded and audited.")
    return _back_to_day(request)


@require_role("instructor")
@require_POST
def flag_review(request, lesson_id):
    try:
        services.flag_lesson_for_review(
            lesson_id=lesson_id,
            user=request.user,
            reason=request.POST.get("reason", "Learner did not attend"),
            expected_version=_require_version(request),
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Sent to the office for outcome review.")
    return redirect("timetable:tasks")


@require_role("learner")
@require_POST
def waitlist(request):
    learner = get_object_or_404(Learner, user=request.user)
    from office.services import learner_enrolments
    active = [row for row in learner_enrolments(learner) if not row["course_exit"]]
    day = _parse_date(request.POST.get("day"))
    today = timezone.localdate()
    if request.POST.get("action") == "leave":
        WaitEntry.objects.filter(learner=learner, day=day).delete()
    elif (day and today <= day <= today + timedelta(days=365)
          and active and learner.course_exit != Learner.Exit.WITHDRAWN):
        if not any(row["available"] > 0 for row in active):
            messages.warning(
                request,
                "You currently have 0 available credits. You will stay on the waitlist, but an offer can only be sent once a credit is available.",
            )
        WaitEntry.objects.get_or_create(learner=learner, day=day)
        messages.success(request, "Joined the waitlist. Check your schedule for offers.")
    else:
        messages.error(request, "Choose a valid day within the next year.")
    return redirect("timetable:day")


@require_role("admin")
@require_POST
@transaction.atomic
def emergency(request, lesson_id):
    now = timezone.now()
    row = get_object_or_404(Lesson.objects.select_for_update(), pk=lesson_id)
    if (row.status != "booked" or row.end <= now or request.POST.get("version") != row.updated_at.isoformat()
            or not request.POST.get("not_started")):
        messages.error(request, "Check the current lesson and confirm that teaching has not started.")
    else:
        block_start = row.start if row.start > now else now
        services.add_instructor_block(
            instructor_id=row.instructor_id,
            starts_at=block_start,
            ends_at=row.end,
            reason="Instructor absent or late",
            actor=request.user,
        )
        recovery.flag(row, "Instructor absent or late", now)
        messages.info(request, recovery.incident_summary([row], request.user))
    return _back_to_day(request)


@require_role("admin")
@require_POST
@transaction.atomic
def close_block(request, block_id):
    try:
        block = services.close_instructor_block(block_id=block_id)
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        ids = Lesson.objects.filter(
            instructor=block.instructor, status="needs_reschedule"
        ).values_list("pk", flat=True)
        count = recovery.retry(ids, actor=request.user)
        messages.success(
            request,
            f"{block.instructor.code} returned to duty. Replacement offers sent: {count}.",
        )
    return _back_to_day(request)


def _week(lessons, selected):
    monday = selected - timedelta(days=selected.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    by_day = {day: [] for day in days}
    day_index = {day: idx for idx, day in enumerate(days)}
    start, _ = services._local_bounds(days[0])
    _, end = services._local_bounds(days[-1])
    rows = {}
    for lesson in lessons.filter(start__gte=start, start__lt=end).order_by("start", "pk"):
        local = timezone.localtime(lesson.start)
        by_day[local.date()].append(lesson)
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
        "by_day": by_day,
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
            purpose=data.get("purpose") or Lesson.Purpose.PRACTICE,
            course_code=data.get("course_code") or None,
            require_login=True,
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
    apply_now = request.POST.get("apply_now") == "yes"
    try:
        services.move_lesson(
            actor=request.user,
            lesson_id=lesson_id,
            instructor_id=data["instructor"].pk,
            vehicle_id=data["vehicle"].pk,
            date=data["date"],
            start_time=data["start_time"],
            propose=not apply_now,
            confirmed=apply_now,
            expected_version=_require_version(request),
            require_login=True,
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        if apply_now:
            messages.success(request, "Lesson moved and confirmed.")
        else:
            messages.success(request, "Move proposed. The original slot stays confirmed until the learner accepts.")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def cancel(request, lesson_id):
    try:
        lesson = services.cancel_lesson(
            lesson_id=lesson_id,
            school=False,
            actor=request.user,
            expected_version=_require_version(request),
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        if lesson.status == Lesson.Status.BOOKED and not lesson.change_pending:
            messages.success(request, "Pending proposal withdrawn. Original booking kept.")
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
            school=True, actor=request.user,
            reason=form.cleaned_data["reason"],
            expected_version=_require_version(request),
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
            actor=request.user,
            date=data["date"], start_time=data["start_time"],
            lesson_id=lesson_id,
            vehicle_id=data["vehicle"].pk,
            instructor_id=data["instructor"].pk,
            expected_version=_require_version(request),
            require_login=True,
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Lesson reassigned. Awaiting learner confirmation.")
    return _back_to_day(request)


def _leave_return(request):
    if request.POST.get("next") == "leave_requests":
        return redirect("timetable:leave_requests")
    if request.POST.get("next") == "instructor":
        raw_id = request.POST.get("instructor", "")
        if raw_id.isdecimal() and len(raw_id) <= 18:
            return redirect("timetable:instructor_detail", instructor_id=int(raw_id))
    return _back_to_day(request)


def _outage_return(request):
    if request.POST.get("next") == "fleet":
        return redirect(reverse("timetable:fleet") + "#availability")
    return _back_to_day(request)


@require_role("admin")
@require_POST
def leave(request):
    form = LeaveForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _leave_return(request)
    data = form.cleaned_data
    try:
        with transaction.atomic():
            _leave, _created, impacted = services.mark_instructor_leave(
                actor=request.user,
                instructor_id=data["instructor"].pk,
                date=data["date"],
                reason=data["reason"],
            )
            summary_msg = recovery.incident_summary(impacted, request.user)
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, summary_msg)
    return _leave_return(request)


@require_role("admin")
@require_POST
def outage(request):
    form = OutageForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _outage_return(request)
    data = form.cleaned_data
    try:
        with transaction.atomic():
            _outage, created, impacted = services.mark_vehicle_unavailable(
                vehicle_id=data["vehicle"].pk,
                ends_at=data["ends_at"],
                reason=data["reason"],
                reported_by=request.user,
            )
            prefix = "Vehicle marked unavailable" if created else "Vehicle outage updated"
            summary_msg = prefix + ". " + recovery.incident_summary(impacted, request.user)
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, summary_msg)
    return _outage_return(request)


@require_role("admin")
@require_POST
def close_outage(request, outage_id):
    try:
        outage_record = services.close_outage(outage_id=outage_id)
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        ids = Lesson.objects.filter(vehicle=outage_record.vehicle, status="needs_reschedule")
        count = recovery.retry(ids.values_list("pk", flat=True), actor=request.user)
        messages.success(request, f"{outage_record.vehicle.code} outage closed. Replacement offers sent: {count}.")
    if request.POST.get("next") == "vehicle" and "outage_record" in locals():
        return redirect("timetable:vehicle_detail", vehicle_id=outage_record.vehicle_id)
    return _outage_return(request)


@require_role("admin", "instructor")
@require_POST
def allow_weather(request, lesson_id):
    role = role_of(request.user)
    hours = weather.forecast()
    with transaction.atomic():
        lesson = get_object_or_404(Lesson.objects.select_for_update().select_related("instructor"), pk=lesson_id)
        if role == "instructor" and lesson.instructor.user_id != request.user.pk:
            raise PermissionDenied
        now = timezone.now()
        weather.apply_forecast([lesson], now, hours=hours)
        if (
            not getattr(lesson, "weather_hold", False)
            or request.POST.get("version") != lesson.updated_at.isoformat()
            or request.POST.get("conditions") != lesson.weather_alert
        ):
            messages.error(request, "The lesson or forecast changed. Review the latest schedule.")
        elif request.POST.get("reviewed") != "yes":
            messages.error(request, "Check local conditions before allowing the class.")
        else:
            WeatherOverride.objects.get_or_create(
                lesson=lesson,
                lesson_version=lesson.updated_at,
                conditions=lesson.weather_alert,
                defaults={"allowed_by": request.user, "role": role},
            )
            messages.success(request, "Class allowed for the reviewed forecast. The alert stays visible.")
    return redirect(f"{_day_url(timezone.localdate(lesson.start))}#lesson-{lesson.pk}")


@require_role("admin", "instructor")
@require_POST
def revoke_weather(request, lesson_id):
    role = role_of(request.user)
    with transaction.atomic():
        lesson = get_object_or_404(Lesson.objects.select_for_update().select_related("instructor"), pk=lesson_id)
        if role == "instructor" and lesson.instructor.user_id != request.user.pk:
            raise PermissionDenied
        if request.POST.get("version") != lesson.updated_at.isoformat():
            messages.error(request, "This lesson changed in another tab. Refresh the schedule and try again.")
            return redirect(f"{_day_url(timezone.localdate(lesson.start))}#lesson-{lesson.pk}")
        deleted, _ = WeatherOverride.objects.filter(lesson=lesson, lesson_version=lesson.updated_at).delete()
        if deleted:
            messages.info(request, "Weather approval revoked. Hold is back in effect.")
        else:
            messages.info(request, "No active weather approval to revoke.")
    return redirect(f"{_day_url(timezone.localdate(lesson.start))}#lesson-{lesson.pk}")


@require_role("instructor")
@require_POST
def vehicle_issue(request, lesson_id):
    try:
        issue, created = services.report_vehicle_issue(
            user=request.user,
            lesson_id=lesson_id,
            vehicle_id=request.POST.get("vehicle_id", ""),
            note=request.POST.get("reason", ""),
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        status = "sent to the office" if created else "already reported"
        messages.success(request, f"{issue.vehicle.code} issue {status}. Bookings are unchanged.")
    url = _day_url(_return_date(request))
    if request.POST.get("show_previous") == "1":
        url += "&show_previous=1"
    return redirect(url)


@require_role("instructor")
@require_POST
def breakdown(request, lesson_id):
    try:
        with transaction.atomic():
            outage_record, created, impacted = services.report_breakdown(
                user=request.user,
                vehicle_id=request.POST.get("vehicle_id"),
                lesson_id=lesson_id,
                reason=request.POST.get("reason", ""),
            )
            prefix = "Breakdown recorded" if created else "Breakdown updated"
            summary_msg = (
                f"{prefix} for {outage_record.vehicle.code}; "
                + recovery.incident_summary(impacted, request.user)
            )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, summary_msg)
    return _back_to_day(request)


@require_role("instructor")
@require_POST
def training_note(request, lesson_id):
    try:
        lesson = services.save_training_draft(
            lesson_id=lesson_id,
            user=request.user,
            skill=request.POST.get("skill", ""),
            note=request.POST.get("note", ""),
        )
    except services.ScheduleError as exc:
        messages.error(request, str(exc))
        return _back_to_day(request)
    messages.success(request, "Draft saved. Review it in Tasks after the lesson.")
    if lesson.end <= timezone.now():
        return redirect(f"{reverse('timetable:tasks')}?lesson={lesson.pk}#entry-{lesson.pk}")
    return redirect(f"{_day_url(timezone.localdate(lesson.start))}#lesson-{lesson.pk}")


@require_role("instructor")
@require_safe
def instructor_tasks(request):
    instructor = getattr(request.user, "instructor", None)
    if instructor is None:
        raise PermissionDenied
    now = timezone.now()
    pending, tests = services.instructor_tasks(instructor, now)
    focus = _int_or_none(request.GET.get("lesson"))
    pending = list(pending)
    if pending and not any(item.pk == focus for item in pending):
        focus = pending[0].pk
    return render(
        request,
        "timetable/instructor_tasks.html",
        {
            "pending_completion": pending,
            "active_tests": tests,
            "focus": focus,
            "now": now,
            "skill_suggestions": SKILL_SUGGESTIONS,
        },
    )


@require_role("instructor")
@require_POST
def complete(request, lesson_id):
    from_tasks = request.POST.get("return_to") == "tasks"
    retry_url = f"{reverse('timetable:tasks')}?lesson={lesson_id}"
    form = CompleteForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return redirect(retry_url) if from_tasks else _back_to_day(request)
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
        if from_tasks:
            return redirect("timetable:tasks")
    return redirect(retry_url) if from_tasks else _back_to_day(request)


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
    forecast = weather.apply_forecast([lesson], now)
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
                        msg += " Vehicle marked out of service. " + recovery.incident_summary(impacted, request.user)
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
        "weather": forecast,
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
