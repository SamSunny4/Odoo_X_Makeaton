from datetime import timedelta

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from core.roles import ROLES, require_role, role_of
from timetable.models import Lesson


@never_cache
@require_role(*ROLES)
@require_safe
def updates(request):
    """A short-lived browser poll, restricted to the signed-in timetable."""
    role = role_of(request.user)
    now = timezone.now()
    tomorrow = timezone.localdate(now) + timedelta(days=1)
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
    due = sum(state == "booked" and timezone.localdate(start) == tomorrow
              for state, _, start, *_ in rows)
    notices = []
    if waiting:
        notices.append(f"Awaiting reassignment ({waiting})")
    if changed and role == "learner":
        notices.append(f"Changed lessons to confirm ({changed})")
    if due and role != "admin":
        notices.append(f"Tomorrow’s lessons ({due})")
    # Send only a change marker and counts, never personal or booking details.
    return JsonResponse({"notice": " · ".join(notices), "revision": str(hash(tuple(rows)))})
