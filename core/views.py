from django.shortcuts import render
from django.views.decorators.http import require_safe

from .roles import ROLES, require_role


@require_role(*ROLES)
@require_safe
def home(request):
    return render(request, "core/home.html")
