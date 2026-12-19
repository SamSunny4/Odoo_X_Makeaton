from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from office import services as office
from timetable import services as timetable

from .models import Learner
from .roles import ROLES, require_role, role_of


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
    elif role == "learner":
        context["balance"] = office.summary(request.user)["balance_paise"]
        if profile.stage == Learner.Stage.ENROLLED:
            if schedule["available"] is not None and schedule["reserved"] is not None:
                context["unused"] = schedule["available"] + schedule["reserved"]
    return render(request, "core/home.html", context)
