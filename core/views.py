from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from office import services as office
from timetable import fleet as timetable_fleet
from timetable import services as timetable

from .models import Learner
from .roles import ROLES, require_role, role_of


ALLOWED_REVENUE_WINDOWS = {"7": 7, "30": 30, "90": 90, "all": None}


@never_cache
@require_role("admin")
@require_safe
def revenue(request):
    window_key = request.GET.get("days", "30")
    if window_key not in ALLOWED_REVENUE_WINDOWS:
        window_key = "30"
    days = ALLOWED_REVENUE_WINDOWS[window_key]
    today = timezone.localdate()

    rev = office.revenue_summary(days=days, today=today)
    econ = timetable_fleet.fleet_economics(days=days, today=today)
    collected_basis = (
        rev["window_collected_paise"] if days is not None else rev["collected_paise"]
    )
    recorded_costs = econ["maintenance_window_paise"] + econ["window_operating_paise"]
    net_cash_paise = collected_basis - recorded_costs

    return render(
        request,
        "core/revenue.html",
        {
            "window_key": window_key,
            "days": days,
            "today": today,
            "rev": rev,
            "econ": econ,
            "collected_basis_paise": collected_basis,
            "recorded_costs_paise": recorded_costs,
            "net_cash_paise": net_cash_paise,
        },
    )


@never_cache
@require_role(*ROLES)
@require_safe
def home(request):
    role = role_of(request.user)
    context = {"today": timezone.localdate()}
    if role == "learner":
        profile = getattr(request.user, "learner", None)
    elif role == "instructor":
        profile = getattr(request.user, "instructor", None)
    else:
        profile = None
    if role != "admin" and profile is None:
        return render(request, "core/home.html", {"missing_profile": True, **context})

    schedule = timetable.summary(request.user)
    context["schedule"] = schedule
    if role == "admin":
        context["alerts"] = office.summary(request.user)["expiry_alerts"]
    elif role == "instructor":
        from timetable.fleet import instructor_compliance
        from timetable.models import InstructorLeave, InstructorProfile

        inst_profile = InstructorProfile.objects.filter(instructor=profile).first()
        on_leave_today = InstructorLeave.objects.filter(
            instructor=profile, date=context["today"]
        ).exists()
        context.update(
            {
                "instructor_profile": inst_profile,
                "instructor_on_leave_today": on_leave_today,
                "instructor_compliance": instructor_compliance(
                    profile,
                    inst_profile,
                    today=context["today"],
                    on_leave_today=on_leave_today,
                ),
                "instructor_upcoming_leaves": list(
                    InstructorLeave.objects.filter(
                        instructor=profile, date__gte=context["today"]
                    ).order_by("date")[:5]
                ),
            }
        )
    elif role == "learner":
        context["balance"] = office.summary(request.user)["balance_paise"]
        if profile.stage == Learner.Stage.ENROLLED:
            if schedule["available"] is not None and schedule["reserved"] is not None:
                context["unused"] = schedule["available"] + schedule["reserved"]
    return render(request, "core/home.html", context)
