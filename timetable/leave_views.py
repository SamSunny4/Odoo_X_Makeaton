"""Instructor applications and office decisions for whole days of leave."""
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from core.models import Instructor
from core.roles import require_role, role_of
from . import services
from .models import InstructorLeave, LeaveRequest, Lesson
from .validators import FreeTextError, clean_free_text


class Application(forms.Form):
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    reason = forms.CharField(max_length=200, required=False, label="Reason (optional)")

    def clean_date(self):
        day = self.cleaned_data["date"]
        if day < timezone.localdate():
            raise forms.ValidationError("Choose today or a future date.")
        return day

    def clean_reason(self):
        try:
            return clean_free_text(self.cleaned_data["reason"], field_name="reason",
                                   max_length=200, required=False)
        except FreeTextError as exc:
            raise forms.ValidationError(str(exc)) from exc


@require_role("admin", "instructor")
@require_http_methods(["GET", "POST"])
def requests_page(request):
    office = role_of(request.user) == "admin"
    today = timezone.localdate()
    requests = LeaveRequest.objects.select_related("instructor")
    approved = InstructorLeave.objects.select_related("instructor").filter(date__gte=today)
    form = None
    if office:
        if request.method == "POST":
            raise PermissionDenied
    else:
        instructor = get_object_or_404(Instructor, user=request.user)
        requests = requests.filter(instructor=instructor)
        approved = approved.filter(instructor=instructor)
        form = Application(request.POST if request.method == "POST" else None, initial={"date": today})
        form.fields["date"].widget.attrs["min"] = today.isoformat()
        if form.is_valid():
            day = form.cleaned_data["date"]
            with transaction.atomic():
                if approved.filter(date=day).exists():
                    form.add_error("date", "You already have approved leave on this date.")
                else:
                    _, created = LeaveRequest.objects.get_or_create(
                        instructor=instructor, date=day, status="pending",
                        defaults={"reason": form.cleaned_data["reason"]},
                    )
                    if created:
                        messages.success(request, "Request sent. Your schedule stays active until approval.")
                    else:
                        messages.info(request, "The office already has your request for that date.")
                    return redirect("timetable:leave_requests")

    pending = list(requests.filter(status="pending", date__gte=today).order_by("date", "requested_at"))
    if pending:
        bookings = Lesson.objects.filter(
            instructor_id__in={r.instructor_id for r in pending},
            status="booked", start__date__in={r.date for r in pending}, end__gt=timezone.now(),
        ).values("instructor_id", "start__date").annotate(total=Count("pk"))
        counts = {(b["instructor_id"], b["start__date"]): b["total"] for b in bookings}
        for item in pending:
            item.affected = counts.get((item.instructor_id, item.date), 0)
    return render(request, "timetable/leave_requests.html", {
        "office": office, "form": form, "pending": pending, "approved": approved,
        "history": requests.exclude(status="pending", date__gte=today).order_by("-requested_at")[:15],
    })


@require_role("admin", "instructor")
@require_POST
@transaction.atomic
def decide(request, pk, action):
    office = role_of(request.user) == "admin"
    if action not in (("approve", "decline") if office else ("withdraw",)):
        raise PermissionDenied
    rows = LeaveRequest.objects.select_for_update()
    if not office:
        rows = rows.filter(instructor__user=request.user)
    item = get_object_or_404(rows, pk=pk)
    now = timezone.now()
    if item.status != "pending" or item.date < timezone.localdate(now):
        messages.error(request, "This request has expired or has already been handled.")
    elif action == "approve":
        try:
            _, _, impacted = services.mark_instructor_leave(
                instructor_id=item.instructor_id, date=item.date, reason=item.reason,
                now=now, actor=request.user,
            )
        except services.ScheduleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Leave approved. Lessons needing reassignment: {len(impacted)}.")
            if impacted:
                return redirect(reverse("timetable:day") + "?date=" + item.date.isoformat() + "#unresolved")
    else:
        item.status = "declined" if office else "withdrawn"
        item.decided_at = now
        item.decided_by = request.user
        item.save(update_fields=["status", "decided_at", "decided_by"])
        messages.success(request, f"Request {item.status}.")
    return redirect("timetable:leave_requests")
