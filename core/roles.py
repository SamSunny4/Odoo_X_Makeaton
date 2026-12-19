from functools import wraps
from django.conf import settings

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

ROLES = ("admin", "instructor", "learner")


def role_of(user):
    if not user.is_authenticated or not user.is_active:
        return None
    roles = list(user.groups.filter(name__in=ROLES).values_list("name", flat=True))
    if roles == ["instructor"]:
        profile = getattr(getattr(user, "instructor", None), "profile", None)
        if profile and not profile.active:
            return None
    return roles[0] if len(roles) == 1 else None


def require_role(*roles):
    def decorator(view):
        @login_required
        @wraps(view)
        def checked(request, *args, **kwargs):
            role = role_of(request.user)
            if role is None or role not in roles:
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return checked

    return decorator


def role_context(request):
    return {"role": role_of(request.user), "offline": settings.OTP_MODE == "offline"}
