from datetime import timedelta

from django.db.models import Exists, OuterRef, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from core.roles import ROLES, require_role, role_of
from office.services import active_callback_count, overdue_installment_summary
from timetable import weather
from timetable.models import ContactAttempt, LeaveRequest, Lesson, TestChecklist, VehicleIssue


@never_cache
@require_role(*ROLES)
@require_safe
def updates(request):
    """A short-lived browser poll, restricted to the signed-in timetable."""
    role = role_of(request.user)
    now = timezone.now()
    today = timezone.localdate(now)
    tomorrow = today + timedelta(days=1)
    lessons = Lesson.objects.filter(end__gt=now)
    if role == "learner":
        lessons = lessons.filter(learner__user=request.user)
    elif role == "instructor":
        lessons = lessons.filter(instructor__user=request.user)
    rows = list(lessons.order_by("start").values_list(
        "status", "change_pending", "start", "updated_at", "vehicle_id", "instructor_id"
    ))
    waiting = sum(state == "needs_reschedule" for state, *_ in rows)
    changed = sum(state == "booked" and pending for state, pending, *_ in rows)
    due = sum(state == "booked" and not pending and timezone.localdate(start) == tomorrow
              for state, pending, start, *_ in rows)
    notices = []
    extra = []
    if waiting:
        notices.append(f"Awaiting reassignment ({waiting})")
    if changed and role == "learner":
        notices.append(f"Changed lessons to confirm ({changed})")
    if role == "admin":
        if changed:
            urgent = lessons.filter(
                status="booked", change_pending=True, recovery_due__lte=now + timedelta(hours=2)
            ).exclude(
                Exists(ContactAttempt.objects.filter(lesson=OuterRef("pk"), reached=True))
            ).count()
            if urgent:
                notices.append(f"Unreached learners before offers expire ({urgent})")
        pending_leaves = LeaveRequest.objects.filter(
            status="pending", date__gte=today, instructor__profile__active=True
        ).count()
        open_issues = (
            VehicleIssue.objects.filter(reviewed_at__isnull=True).count()
            + TestChecklist.objects.filter(has_issue=True, reviewed_at__isnull=True).count()
        )
        overdue_outcomes = Lesson.objects.filter(
            status="booked", change_pending=False
        ).filter(
            Q(outcome_review_needed=True) | Q(end__lte=now - timedelta(hours=2))
        ).count()
        callbacks_due = active_callback_count(today)
        overdue_installments = overdue_installment_summary(today)["learners"]
        extra = [pending_leaves, open_issues, overdue_outcomes, callbacks_due, overdue_installments]
        if pending_leaves:
            notices.append(f"Leave requests pending ({pending_leaves})")
        if open_issues:
            notices.append(f"Vehicle issues awaiting review ({open_issues})")
        if overdue_outcomes:
            notices.append(f"Overdue lesson outcomes ({overdue_outcomes})")
        if callbacks_due:
            notices.append(f"Callbacks due ({callbacks_due})")
        if overdue_installments:
            notices.append(f"Installments overdue ({overdue_installments})")
    elif role == "instructor":
        from timetable.services import instructor_tasks
        instructor = getattr(request.user, "instructor", None)
        if instructor:
            notes, tests = instructor_tasks(instructor, now)
            task_total = notes.count() + tests.count()
            recent_decisions = LeaveRequest.objects.filter(
                instructor=instructor,
                status__in=("approved", "declined", "reversed"),
                decided_at__gte=now - timedelta(days=7),
            ).count()
            extra = [task_total, recent_decisions]
            if task_total:
                notices.append(f"Tasks due ({task_total})")
            if recent_decisions:
                notices.append(f"Leave updates ({recent_decisions})")
    if due and role != "admin":
        notices.append(f"Tomorrow’s lessons ({due})")
    # Only the affected date and forecast are needed to link to the scoped schedule.
    check = weather.apply_forecast(
        lessons.filter(status="booked", start__date__lte=tomorrow).only(
            "start", "end", "status", "updated_at"
        ), now,
    )
    alert_date = None
    if check and check["alerts"]:
        event = (check["holds"] or check["alerts"])[0]
        local = timezone.localtime(event.start)
        alert_date = local.date().isoformat()
        status = "Weather hold" if event.weather_hold else "Class allowed"
        notices.insert(0, f"{status} · {local:%d %b %H:%M} · {event.weather_alert}")
    return JsonResponse({
        "notice": " · ".join(notices),
        "revision": str(hash((tuple(rows), tuple(extra)))),
        "weather_date": alert_date,
    })
