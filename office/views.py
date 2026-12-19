"""Read-only placeholders until the office app is implemented."""
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from core.courses import COURSES
from core.models import Learner
from core.roles import require_role, role_of


@require_safe
def landing(request):
    return render(request, "office/landing.html", {"courses": COURSES.values()})


@require_role("admin")
@require_safe
def index(request):
    return render(request, "office/placeholder.html", {"heading": "Learner search"})


@require_role("admin")
@require_safe
def collections(request):
    return render(request, "office/placeholder.html", {"heading": "Collections"})


@require_role("admin", "learner")
@require_safe
def detail(request, learner_id):
    records = Learner.objects.all()
    if role_of(request.user) == "learner":
        records = records.filter(user=request.user)
    learner = get_object_or_404(records, pk=learner_id)
    return render(request, "office/placeholder.html", {"heading": learner.name})
