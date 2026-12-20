from django.contrib import messages
from . import recovery
from core import access
from django.views.decorators.cache import never_cache
from django.db import transaction
from django.views.decorators.debug import sensitive_post_parameters
from django.db.models import Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.models import Instructor, Vehicle
from core.roles import require_role

from .fleet import (
    REPEATED_OUTAGE_DAYS,
    create_instructor_with_profile,
    create_vehicle_with_profile,
    equalisation_overview,
    fleet_overview,
    instructor_compliance,
    instructors_overview,
    record_service_log,
    update_instructor_and_profile,
    update_vehicle_profile,
    vehicle_compliance,
)
from .fleet_forms import (
    InstructorCreateForm,
    InstructorDetailForm,
    ServiceLogForm,
    VehicleCreateForm,
    VehicleProfileForm,
)
from .forms import LeaveForm, OutageForm
from .models import (
    InstructorLeave,
    InstructorProfile,
    LeaveRequest,
    Lesson,
    ServiceLog,
    TestChecklist,
    VehicleIssue,
    VehicleOutage,
    VehicleProfile,
)
from .services import ScheduleError

FORBIDDEN_KEYS = frozenset(
    {
        "aadhaar",
        "aadhar",
        "pan",
        "passport",
        "rc_number",
        "registration_number",
        "policy_number",
        "insurance_number",
        "dl_number",
        "licence_number",
        "license_number",
        "badge_number",
        "id_number",
        "file",
        "upload",
        "document",
        "photo",
        "signature",
        "role",
    }
)


def _reject_uploads_or_sensitive(request):
    if request.FILES:
        return HttpResponseBadRequest("File uploads are disabled.")
    submitted = {key.lower() for key in request.POST.keys()}
    if submitted & FORBIDDEN_KEYS:
        return HttpResponseBadRequest("Unexpected sensitive fields were rejected.")
    return None


def _vehicle_initial(vehicle, profile):
    if profile is None:
        return {
            "transmission": (
                VehicleProfile.Transmission.GEARLESS
                if vehicle.kind == Vehicle.Kind.SCOOTER
                else VehicleProfile.Transmission.MANUAL
            ),
            "fuel_type": VehicleProfile.FuelType.PETROL,
            "active": True,
            "odometer_km": 0,
            "last_service_km": 0,
            "service_interval_km": 3000 if vehicle.kind == Vehicle.Kind.SCOOTER else 5000,
            "daily_cost": "",
        }
    whole, frac = divmod(profile.daily_cost_paise or 0, 100)
    cost_str = f"{whole}.{frac:02d}" if frac else (str(whole) if whole else "")
    return {
        "make_model": profile.make_model,
        "transmission": profile.transmission,
        "fuel_type": profile.fuel_type,
        "model_year": profile.model_year,
        "colour": profile.colour,
        "active": profile.active,
        "dual_control_fitted": profile.dual_control_fitted,
        "l_plate_displayed": profile.l_plate_displayed,
        "branding_displayed": profile.branding_displayed,
        "rc_verified": profile.rc_verified,
        "insurance_provider": profile.insurance_provider,
        "insurance_valid_until": profile.insurance_valid_until,
        "puc_valid_until": profile.puc_valid_until,
        "fitness_valid_until": profile.fitness_valid_until,
        "road_tax_valid_until": profile.road_tax_valid_until,
        "odometer_km": profile.odometer_km,
        "last_service_km": profile.last_service_km,
        "service_interval_km": profile.service_interval_km,
        "next_service_due": profile.next_service_due,
        "avg_kmpl": profile.avg_kmpl,
        "daily_cost": cost_str,
        "notes": profile.notes,
    }


def _vehicle_detail_context(vehicle, *, profile_form=None, service_form=None):
    today = timezone.localdate()
    now = timezone.now()
    profile = VehicleProfile.objects.filter(vehicle=vehicle).first()
    active_outage = (
        VehicleOutage.objects.filter(vehicle=vehicle, starts_at__lte=now)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
        .order_by("starts_at", "pk")
        .first()
    )
    from datetime import timedelta

    recent_outage_count = VehicleOutage.objects.filter(
        vehicle=vehicle, starts_at__gte=now - timedelta(days=REPEATED_OUTAGE_DAYS)
    ).count()
    compliance = vehicle_compliance(
        vehicle,
        profile,
        today=today,
        active_outage=active_outage,
        recent_outage_count=recent_outage_count,
    )
    all_vehicles = list(Vehicle.objects.order_by("kind", "code"))
    service_logs = list(ServiceLog.objects.filter(vehicle=vehicle)[:15])
    outages = list(VehicleOutage.objects.filter(vehicle=vehicle)[:10])
    test_checklists = list(
        TestChecklist.objects.filter(vehicle=vehicle)
        .select_related("instructor", "lesson", "lesson__learner", "outage")
        .order_by("-updated_at", "-pk")[:15]
    )
    upcoming = list(
        Lesson.objects.filter(
            vehicle=vehicle,
            status__in=(Lesson.Status.BOOKED, Lesson.Status.NEEDS_RESCHEDULE),
            end__gt=now,
        )
        .select_related("learner", "instructor")
        .order_by("start", "pk")[:12]
    )
    return {
        "vehicle": vehicle,
        "profile": profile,
        "all_vehicles": all_vehicles,
        "active_outage": active_outage,
        "compliance": compliance,
        "profile_form": profile_form
        or VehicleProfileForm(initial=_vehicle_initial(vehicle, profile)),
        "service_form": service_form
        or ServiceLogForm(
            initial={
                "service_date": today,
                "odometer_km": profile.odometer_km if profile else 0,
            }
        ),
        "service_logs": service_logs,
        "vehicle_issues": vehicle.issues.select_related("instructor"),
        "outages": outages,
        "test_checklists": test_checklists,
        "upcoming": upcoming,
        "today": today,
        "now": now,
    }


def _instructor_initial(instructor, profile):
    return {
        "name": instructor.name,
        "shift_start": instructor.shift_start,
        "shift_end": instructor.shift_end,
        "phone": profile.phone if profile else "",
        "teaches_car": profile.teaches_car if profile else True,
        "woman_instructor": profile.woman_instructor if profile else False,
        "hourly_rate": profile.hourly_paise / 100 if profile else 0,
        "teaches_scooter": profile.teaches_scooter if profile else False,
        "languages": profile.languages if profile else "English, Marathi, Hindi",
        "active": profile.active if profile else True,
        "experience_years": profile.experience_years if profile else 0,
        "qualification_10th_seen": profile.qualification_10th_seen if profile else False,
        "mechanic_cert_seen": profile.mechanic_cert_seen if profile else False,
        "instructor_licence_seen": profile.instructor_licence_seen if profile else False,
        "instructor_licence_valid_until": (
            profile.instructor_licence_valid_until if profile else None
        ),
        "traffic_rules_assessed": profile.traffic_rules_assessed if profile else False,
        "notes": profile.notes if profile else "",
    }


def _instructor_detail_context(instructor, *, form=None):
    today = timezone.localdate()
    now = timezone.now()
    profile = InstructorProfile.objects.filter(instructor=instructor).first()
    on_leave_today = InstructorLeave.objects.filter(
        instructor=instructor, date=today
    ).exists()
    compliance = instructor_compliance(
        instructor, profile, today=today, on_leave_today=on_leave_today
    )
    leaves = list(
        InstructorLeave.objects.filter(instructor=instructor, date__gte=today).order_by(
            "date"
        )[:15]
    )
    upcoming = list(
        Lesson.objects.filter(
            instructor=instructor,
            status__in=(Lesson.Status.BOOKED, Lesson.Status.NEEDS_RESCHEDULE),
            end__gt=now,
        )
        .select_related("learner", "vehicle")
        .order_by("start", "pk")[:12]
    )
    open_outcomes = Lesson.objects.filter(
        instructor=instructor,
        status=Lesson.Status.BOOKED,
        start__lte=now,
    ).count()
    return {
        "instructor": instructor,
        "profile": profile,
        "all_instructors": list(Instructor.objects.order_by("code")),
        "on_leave_today": on_leave_today,
        "open_outcomes": open_outcomes,
        "compliance": compliance,
        "form": form or InstructorDetailForm(initial=_instructor_initial(instructor, profile)),
        "leave_form": LeaveForm(initial={"instructor": instructor.pk, "date": today}),
        "leaves": leaves,
        "upcoming": upcoming,
        "today": today,
        "now": now,
    }


def _issue_vehicles():
    return Vehicle.objects.filter(
        Q(issues__isnull=False, issues__reviewed_at__isnull=True)
        | Q(test_checklists__has_issue=True, test_checklists__reviewed_at__isnull=True)
    ).distinct().order_by("code")


def _fleet_availability_context():
    now = timezone.now()
    return {
        "outage_form": OutageForm(),
        "open_outages": VehicleOutage.objects.filter(
            Q(ends_at__isnull=True) | Q(ends_at__gt=now)
        )
        .select_related("vehicle")
        .order_by("-starts_at"),
    }


def _pending_leave_count():
    return LeaveRequest.objects.filter(
        status=LeaveRequest.Status.PENDING,
        date__gte=timezone.localdate(),
        instructor__profile__active=True,
    ).count()


@require_role("admin")
@require_safe
def fleet(request):
    vehicle_jump = request.GET.get("vehicle")
    if vehicle_jump and vehicle_jump.isdigit():
        if Vehicle.objects.filter(pk=int(vehicle_jump)).exists():
            return redirect("timetable:vehicle_detail", vehicle_id=int(vehicle_jump))
    kind_filter = request.GET.get("kind", "all")
    if kind_filter not in ("all", "car", "scooter"):
        kind_filter = "all"
    context = fleet_overview(kind_filter=kind_filter)
    context["create_form"] = VehicleCreateForm()
    context["issue_vehicles"] = _issue_vehicles()
    context.update(_fleet_availability_context())
    return render(request, "timetable/fleet.html", context)


@require_role("admin")
@require_POST
def review_issue(request, issue_id):
    issue = get_object_or_404(VehicleIssue, pk=issue_id)
    VehicleIssue.objects.filter(pk=issue.pk, reviewed_at=None).update(reviewed_at=timezone.now())
    messages.success(request, "Issue marked as reviewed. Vehicle availability is unchanged.")
    return redirect("timetable:vehicle_detail", vehicle_id=issue.vehicle_id)


@require_role("admin")
@require_POST
def review_checklist_issue(request, checklist_id):
    checklist = get_object_or_404(TestChecklist, pk=checklist_id)
    TestChecklist.objects.filter(pk=checklist.pk, has_issue=True, reviewed_at=None).update(
        reviewed_at=timezone.now(), reviewed_by=request.user
    )
    messages.success(request, "Test checklist issue marked as reviewed. Outage status is unchanged.")
    return redirect("timetable:vehicle_detail", vehicle_id=checklist.vehicle_id)


@require_role("admin")
@require_safe
def equalisation(request):
    kind_filter = request.GET.get("kind", "car")
    if kind_filter not in ("car", "scooter", "all"):
        kind_filter = "car"
    context = equalisation_overview(kind_filter=kind_filter)
    return render(request, "timetable/equalisation.html", context)


@require_role("admin")
@require_POST
def vehicle_create(request):
    rejected = _reject_uploads_or_sensitive(request)
    if rejected is not None:
        return rejected
    form = VehicleCreateForm(request.POST)
    if not form.is_valid():
        context = fleet_overview(kind_filter="all")
        context["create_form"] = form
        context["issue_vehicles"] = _issue_vehicles()
        context.update(_fleet_availability_context())
        return render(request, "timetable/fleet.html", context, status=400)
    try:
        vehicle, _ = create_vehicle_with_profile(
            code=form.cleaned_data["code"],
            kind=form.cleaned_data["kind"],
            make_model=form.cleaned_data["make_model"],
            transmission=form.cleaned_data.get("transmission") or None,
            fuel_type=form.cleaned_data.get("fuel_type") or None,
            model_year=form.cleaned_data.get("model_year"),
            odometer_km=form.cleaned_data.get("odometer_km") or 0,
            actor=request.user,
        )
    except ScheduleError as exc:
        form.add_error(None, str(exc))
        context = fleet_overview(kind_filter="all")
        context["create_form"] = form
        context["issue_vehicles"] = _issue_vehicles()
        context.update(_fleet_availability_context())
        return render(request, "timetable/fleet.html", context, status=400)
    messages.success(request, f"Vehicle {vehicle.code} added to the fleet.")
    return redirect("timetable:vehicle_detail", vehicle_id=vehicle.pk)


@require_role("admin")
@require_http_methods(["GET", "POST"])
def vehicle_detail(request, vehicle_id):
    vehicle = get_object_or_404(Vehicle, pk=vehicle_id)
    if request.method == "POST":
        rejected = _reject_uploads_or_sensitive(request)
        if rejected is not None:
            return rejected
        form = VehicleProfileForm(request.POST)
        if not form.is_valid():
            return render(
                request,
                "timetable/vehicle_detail.html",
                _vehicle_detail_context(vehicle, profile_form=form),
                status=400,
            )
        try:
            update_vehicle_profile(
                vehicle_id=vehicle.pk, data=form.cleaned_data, actor=request.user
            )
        except ScheduleError as exc:
            form.add_error(None, str(exc))
            return render(
                request,
                "timetable/vehicle_detail.html",
                _vehicle_detail_context(vehicle, profile_form=form),
                status=400,
            )
        recovery.sweep(scope={"vehicle": vehicle}, actor=request.user)
        messages.success(request, f"Saved details for {vehicle.code}.")
        return redirect("timetable:vehicle_detail", vehicle_id=vehicle.pk)
    return render(
        request, "timetable/vehicle_detail.html", _vehicle_detail_context(vehicle)
    )


@require_role("admin")
@require_POST
def vehicle_service(request, vehicle_id):
    rejected = _reject_uploads_or_sensitive(request)
    if rejected is not None:
        return rejected
    vehicle = get_object_or_404(Vehicle, pk=vehicle_id)
    form = ServiceLogForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "timetable/vehicle_detail.html",
            _vehicle_detail_context(vehicle, service_form=form),
            status=400,
        )
    try:
        record_service_log(
            vehicle_id=vehicle.pk,
            service_date=form.cleaned_data["service_date"],
            odometer_km=form.cleaned_data["odometer_km"],
            kind=form.cleaned_data["kind"],
            cost_paise=form.cleaned_data["cost_paise"],
            summary=form.cleaned_data["summary"],
            next_service_due=form.cleaned_data.get("next_service_due"),
            actor=request.user,
        )
    except ScheduleError as exc:
        form.add_error(None, str(exc))
        return render(
            request,
            "timetable/vehicle_detail.html",
            _vehicle_detail_context(vehicle, service_form=form),
            status=400,
        )
    messages.success(request, f"Maintenance entry logged for {vehicle.code}.")
    return redirect("timetable:vehicle_detail", vehicle_id=vehicle.pk)


@require_role("admin")
@require_safe
def instructors(request):
    jump = request.GET.get("instructor")
    if jump and jump.isdigit():
        if Instructor.objects.filter(pk=int(jump)).exists():
            return redirect("timetable:instructor_detail", instructor_id=int(jump))
    shift_filter = request.GET.get("shift", "all")
    if shift_filter not in ("all", "morning", "evening"):
        shift_filter = "all"
    onboarding_filter = request.GET.get("onboarding", "all")
    if onboarding_filter not in ("all", "needs_setup"):
        onboarding_filter = "all"
    context = instructors_overview(shift_filter=shift_filter, onboarding_filter=onboarding_filter)
    context["create_form"] = InstructorCreateForm()
    context["pending_leave_count"] = _pending_leave_count()
    return render(request, "timetable/instructors.html", context)


@require_role("admin")
@require_POST
@transaction.atomic
def instructor_create(request):
    rejected = _reject_uploads_or_sensitive(request)
    if rejected is not None:
        return rejected
    form = InstructorCreateForm(request.POST)
    if not form.is_valid():
        context = instructors_overview(shift_filter="all")
        context["create_form"] = form
        return render(request, "timetable/instructors.html", context, status=400)
    try:
        instructor, _ = create_instructor_with_profile(
            code=form.cleaned_data["code"],
            name=form.cleaned_data["name"],
            shift_start=form.cleaned_data["shift_start"],
            shift_end=form.cleaned_data["shift_end"],
            phone=form.cleaned_data.get("phone", ""),
            experience_years=form.cleaned_data.get("experience_years") or 0,
            teaches_car=form.cleaned_data.get("teaches_car", True),
            teaches_scooter=form.cleaned_data.get("teaches_scooter", False),
            actor=request.user,
        )
    except ScheduleError as exc:
        form.add_error(None, str(exc))
        context = instructors_overview(shift_filter="all")
        context["create_form"] = form
        return render(request, "timetable/instructors.html", context, status=400)
    access.invite(request, instructor)
    messages.success(request, f"Instructor {instructor.code} added.")
    return redirect("timetable:instructor_detail", instructor_id=instructor.pk)


@require_role("admin")
@require_http_methods(["GET", "POST"])
@never_cache
def instructor_detail(request, instructor_id):
    instructor = get_object_or_404(Instructor, pk=instructor_id)
    if request.method == "POST":
        rejected = _reject_uploads_or_sensitive(request)
        if rejected is not None:
            return rejected
        form = InstructorDetailForm(request.POST)
        if not form.is_valid():
            return render(
                request,
                "timetable/instructor_detail.html",
                _instructor_detail_context(instructor, form=form),
                status=400,
            )
        try:
            update_instructor_and_profile(
                instructor_id=instructor.pk,
                data=form.cleaned_data,
                actor=request.user,
            )
        except ScheduleError as exc:
            form.add_error(None, str(exc))
            return render(
                request,
                "timetable/instructor_detail.html",
                _instructor_detail_context(instructor, form=form),
                status=400,
            )
        recovery.sweep(scope={"instructor": instructor}, actor=request.user)
        instructor.refresh_from_db()
        if instructor.profile.active and not instructor.user_id and instructor.profile.phone:
            access.invite(request, instructor)
        messages.success(request, f"Saved details for {instructor.code}.")
        return redirect("timetable:instructor_detail", instructor_id=instructor.pk)
    return render(
        request,
        "timetable/instructor_detail.html",
        {**_instructor_detail_context(instructor), "invitation": access.take_invitation(request, instructor)},
    )


@require_role("admin")
@require_POST
@sensitive_post_parameters("new_password1", "new_password2")
@transaction.atomic
def instructor_login(request, instructor_id):
    instructor = get_object_or_404(Instructor.objects.select_for_update(), pk=instructor_id)
    access.invite(request, instructor)
    return redirect("timetable:instructor_detail", instructor_id=instructor.pk)


@require_role("admin")
@require_POST
@transaction.atomic
def instructor_confirm_delivery(request, instructor_id):
    instructor = get_object_or_404(Instructor.objects.select_for_update(), pk=instructor_id)
    access.mark_delivered(request, instructor)
    return redirect("timetable:instructor_detail", instructor_id=instructor.pk)
