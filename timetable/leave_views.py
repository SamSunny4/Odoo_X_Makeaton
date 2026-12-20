from datetime import timedelta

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
from . import recovery, services
from .forms import LeaveForm
from .models import InstructorLeave, LeaveRequest, Lesson
from .validators import FreeTextError, clean_free_text


class Application(forms.Form):
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    end_date = forms.DateField(
        required=False,
        label="Through date (optional, for multi-day leave)",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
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

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("date")
        end = cleaned.get("end_date")
        if start and end:
            if end < start:
                self.add_error("end_date", "End date must be on or after the start date.")
            elif (end - start).days > 30:
                self.add_error("end_date", "Request at most 31 days at a time.")
        return cleaned


@require_role("admin", "instructor")
@require_http_methods(["GET", "POST"])
def requests_page(request):
    office = role_of(request.user) == "admin"
    today = timezone.localdate()
    requests = LeaveRequest.objects.select_related("instructor__profile")
    approved = InstructorLeave.objects.select_related("instructor").filter(date__gte=today)
    form = None
    if office:
        if request.method == "POST":
            raise PermissionDenied
        pending_qs = requests.filter(status="pending", date__gte=today, instructor__profile__active=True)
    else:
        instructor = get_object_or_404(Instructor, user=request.user)
        requests = requests.filter(instructor=instructor)
        approved = approved.filter(instructor=instructor)
        form = Application(request.POST if request.method == "POST" else None, initial={"date": today})
        form.fields["date"].widget.attrs["min"] = today.isoformat()
        form.fields["end_date"].widget.attrs["min"] = today.isoformat()
        if form.is_valid():
            start_day = form.cleaned_data["date"]
            end_day = form.cleaned_data.get("end_date") or start_day
            days = [start_day + timedelta(days=offset) for offset in range((end_day - start_day).days + 1)]
            created_count = 0
            skipped_approved = 0
            with transaction.atomic():
                existing_approved = set(
                    approved.filter(date__in=days).values_list("date", flat=True)
                )
                for day in days:
                    if day in existing_approved:
                        skipped_approved += 1
                        continue
                    _, created = LeaveRequest.objects.get_or_create(
                        instructor=instructor, date=day, status="pending",
                        defaults={"reason": form.cleaned_data["reason"]},
                    )
                    if created:
                        created_count += 1
            if created_count:
                messages.success(
                    request,
                    f"Submitted {created_count} leave request(s). Your schedule stays active until approval.",
                )
            elif skipped_approved == len(days):
                form.add_error("date", "You already have approved leave on those dates.")
            else:
                messages.info(request, "The office already has your request for those dates.")
            if not form.errors:
                return redirect("timetable:leave_requests")
        pending_qs = requests.filter(status="pending", date__gte=today)

    pending = list(pending_qs.order_by("date", "requested_at"))
    if pending:
        bookings = Lesson.objects.filter(
            instructor_id__in={r.instructor_id for r in pending},
            status="booked", start__date__in={r.date for r in pending}, start__gt=timezone.now(),
        ).values("instructor_id", "start__date").annotate(total=Count("pk"))
        counts = {(b["instructor_id"], b["start__date"]): b["total"] for b in bookings}
        for item in pending:
            item.affected = counts.get((item.instructor_id, item.date), 0)
    return render(request, "timetable/leave_requests.html", {
        "office": office, "form": form, "pending": pending, "approved": approved,
        "pending_leave_count": len(pending) if office else 0,
        "mark_leave_form": LeaveForm(initial={"date": today}) if office else None,
        "history": requests.exclude(status="pending", date__gte=today).order_by("-requested_at")[:15],
    })


@require_role("admin", "instructor")
@require_POST
@transaction.atomic
def decide(request, pk, action):
    office = role_of(request.user) == "admin"
    if action not in (("approve", "decline") if office else ("withdraw",)):
        raise PermissionDenied
    rows = LeaveRequest.objects.select_for_update().select_related("instructor__profile")
    if not office:
        rows = rows.filter(instructor__user=request.user)
    item = get_object_or_404(rows, pk=pk)
    now = timezone.now()
    if item.status != "pending" or item.date < timezone.localdate(now):
        messages.error(request, "This request has expired or has already been handled.")
    elif action == "approve":
        profile = getattr(item.instructor, "profile", None)
        if profile and not profile.active:
            messages.error(request, "Cannot approve leave for an inactive instructor.")
            return redirect("timetable:leave_requests")
        try:
            _, _, impacted = services.mark_instructor_leave(
                instructor_id=item.instructor_id, date=item.date, reason=item.reason,
                now=now, actor=request.user,
            )
        except services.ScheduleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Leave approved. " + recovery.incident_summary(impacted, request.user))
            if impacted:
                return redirect(reverse("timetable:day") + "?date=" + item.date.isoformat() + "#unresolved")
    else:
        item.status = "declined" if office else "withdrawn"
        item.decided_at = now
        item.decided_by = request.user
        item.save(update_fields=["status", "decided_at", "decided_by"])
        messages.success(request, f"Request {item.status}.")
    return redirect("timetable:leave_requests")


@require_role("admin", "instructor")
@require_POST
@transaction.atomic
def reverse_leave(request, pk):
    office = role_of(request.user) == "admin"
    rows = InstructorLeave.objects.select_for_update().select_related("instructor")
    if not office:
        rows = rows.filter(instructor__user=request.user)
    leave = get_object_or_404(rows, pk=pk, date__gte=timezone.localdate())
    next_status = LeaveRequest.Status.REVERSED if office else LeaveRequest.Status.WITHDRAWN
    LeaveRequest.objects.filter(
        instructor=leave.instructor, date=leave.date, status=LeaveRequest.Status.APPROVED
    ).update(status=next_status, decided_at=timezone.now(), decided_by=request.user)
    ids = list(
        Lesson.objects.filter(
            instructor=leave.instructor, start__date=leave.date, status="needs_reschedule"
        ).values_list("pk", flat=True)
    )
    instructor_id = leave.instructor_id
    leave_date = leave.date
    leave.delete()
    count = recovery.retry(ids, actor=request.user)
    if office:
        messages.info(request, f"Leave reversed. {count} replacements offered. Existing offers remain valid.")
        if request.POST.get("next") == "instructor":
            return redirect("timetable:instructor_detail", instructor_id=instructor_id)
    elif count:
        messages.success(request, f"Leave cancelled for {leave_date:%d %b %Y}. {count} replacement offer(s) sent.")
    else:
        messages.success(request, f"Leave cancelled for {leave_date:%d %b %Y}. Your schedule is open again.")
    return redirect("timetable:leave_requests")
