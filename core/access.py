"""Username-based activation and recovery, isolated from student registration."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import Group, User
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from office import otp
from .forms import student_phone
from .models import AccountAccess, Instructor, Learner
from .roles import ROLES


def _role(user):
    roles = list(user.groups.filter(name__in=ROLES).values_list("name", flat=True))
    if user.is_staff or user.is_superuser or len(roles) != 1:
        return None
    if roles == ["instructor"] and hasattr(user, "instructor") and not hasattr(user, "learner"):
        profile = getattr(user.instructor, "profile", None)
        if profile and profile.active:
            return "instructor"
    if roles == ["learner"] and hasattr(user, "learner") and not hasattr(user, "instructor"):
        if user.username == f"student_{user.learner.pk}" and not hasattr(user.learner, "registration"):
            return "learner"
    return None


def _phone(user, role):
    if role == "instructor":
        return student_phone(user.instructor.profile.phone)
    if role == "learner":
        return student_phone(user.learner.phone)


def phone_owner_conflict(raw_phone, *, exclude_learner_id=None, exclude_instructor_id=None, exclude_user_id=None):
    """Return an error message if a normalized 10-digit mobile already belongs to another user/account."""
    phone = student_phone(raw_phone or "")
    if not phone:
        return None
    from timetable.models import InstructorProfile

    profiles = InstructorProfile.objects.exclude(phone="")
    if exclude_instructor_id is not None:
        profiles = profiles.exclude(instructor_id=exclude_instructor_id)
    if exclude_user_id is not None:
        profiles = profiles.exclude(instructor__user_id=exclude_user_id)
    if any(student_phone(other) == phone for other in profiles.values_list("phone", flat=True)):
        return "This number is already assigned to another instructor."

    learners = Learner.objects.filter(Q(user__isnull=False) | Q(registration__isnull=False))
    if exclude_learner_id is not None:
        learners = learners.exclude(pk=exclude_learner_id)
    if exclude_user_id is not None:
        learners = learners.exclude(user_id=exclude_user_id)
    if any((student_phone(other) or other.strip()) == phone for other in learners.values_list("phone", flat=True)):
        return "This mobile number is already assigned to another user account."

    users = User.objects.all()
    if exclude_user_id is not None:
        users = users.exclude(pk=exclude_user_id)
    if users.filter(username=phone).exists() or any(
        student_phone(username) == phone for username in users.values_list("username", flat=True)
    ):
        return "This mobile number is already assigned to another user account."
    return None


def _digest(user, phone, code):
    return salted_hmac("office.invite", f"{user.pk}:{user.get_session_auth_hash()}:{phone}:{code}",
                       algorithm="sha256").hexdigest()


def disable(instructor):
    """Invalidate passwords, existing sessions, and unfinished activation flows."""
    if instructor.user_id:
        user = User.objects.select_for_update().get(pk=instructor.user_id)
        if (user.is_staff or user.is_superuser or hasattr(user, "learner")
                or list(user.groups.filter(name__in=ROLES).values_list("name", flat=True)) != ["instructor"]):
            return
        user.is_active = False
        user.set_unusable_password()
        user.save(update_fields=["is_active", "password"])
        AccountAccess.objects.filter(user=user).update(digest="", expires=None, verified_phone="")
    from timetable.models import LeaveRequest, Lesson
    now = timezone.now()
    LeaveRequest.objects.filter(instructor=instructor, status=LeaveRequest.Status.PENDING).update(
        status=LeaveRequest.Status.WITHDRAWN, decided_at=now
    )
    Lesson.objects.filter(
        instructor=instructor, status=Lesson.Status.BOOKED, start__lte=now
    ).update(
        outcome_review_needed=True,
        outcome_review_reason=f"Instructor {instructor.code} deactivated",
        updated_at=now,
    )


def _record_invite_failure(person, coach, error, now):
    if coach and hasattr(person, "profile"):
        person.profile.onboarding_error = error[:200]
        person.profile.onboarding_attempt_at = now
        person.profile.save(update_fields=["onboarding_error", "onboarding_attempt_at"])
    if person.user_id:
        AccountAccess.objects.update_or_create(
            user_id=person.user_id,
            defaults={"last_error": error[:200], "last_attempt_at": now},
        )


@transaction.atomic
def mark_delivered(request, person):
    if not person.user_id:
        messages.error(request, "Issue an invitation first.")
        return False
    now = timezone.now()
    updated = AccountAccess.objects.filter(user_id=person.user_id, expires__gt=now).update(
        delivered_at=now, delivered_by=request.user
    )
    if updated:
        messages.success(request, "Marked invitation as handed to the recipient.")
        return True
    messages.error(request, "No active invitation found. Issue a fresh code first.")
    return False


@transaction.atomic
def invite(request, person):
    coach = isinstance(person, Instructor)
    role = "instructor" if coach else "learner"
    now = timezone.now()
    if coach and (not hasattr(person, "profile") or not person.profile.active):
        error = "Activate the instructor profile first."
        _record_invite_failure(person, coach, error, now)
        messages.error(request, error)
        return
    if not coach and (hasattr(person, "registration") or person.course_exit == Learner.Exit.WITHDRAWN):
        messages.error(request, "This record is not eligible for a walk-in invitation.")
        return
    phone = student_phone(person.profile.phone if coach else person.phone)
    error = otp.unavailable(request, phone) if phone else "Save a 10-digit mobile number first."
    if error:
        _record_invite_failure(person, coach, error, now)
        messages.warning(request, f"Invitation unavailable. {error}")
        return
    conflict = phone_owner_conflict(
        phone,
        exclude_learner_id=None if coach else person.pk,
        exclude_instructor_id=person.pk if coach else None,
        exclude_user_id=person.user_id,
    )
    if conflict:
        _record_invite_failure(person, coach, conflict, now)
        messages.error(request, conflict)
        return
    username = f"coach_{person.code.lower()}" if coach else f"student_{person.pk}"
    if not person.user_id:
        if User.objects.filter(username__iexact=username).exists():
            msg = "That username is already assigned. Check the record."
            _record_invite_failure(person, coach, msg, now)
            messages.error(request, msg)
            return
        user = User.objects.create_user(username=username, password=None, is_active=False)
        user.groups.add(Group.objects.get_or_create(name=role)[0])
        person.user = user
        person.save(update_fields=["user"])
    user = User.objects.select_for_update().get(pk=person.user_id)
    if _role(user) != role or (not user.is_active and user.has_usable_password()):
        msg = "Check this account's role and status before issuing access."
        _record_invite_failure(person, coach, msg, now)
        messages.error(request, msg)
        return
    code = secrets.token_urlsafe(16)
    AccountAccess.objects.update_or_create(user=user, defaults={
        "digest": _digest(user, phone, code), "issued": now, "expires": now + timedelta(hours=24),
        "invited_by": request.user, "last_error": "", "last_attempt_at": now,
        "delivered_at": None, "delivered_by": None,
    })
    if coach and hasattr(person, "profile"):
        person.profile.onboarding_error = ""
        person.profile.onboarding_attempt_at = now
        person.profile.save(update_fields=["onboarding_error", "onboarding_attempt_at"])
    request.session["issued_invitation"] = {
        "username": user.username, "code": code, "user": user.pk, "issuer": request.user.pk,
        "url": request.build_absolute_uri(reverse("access")), "last_four": phone[-4:],
    }


def take_invitation(request, person):
    item = request.session.get("issued_invitation")
    if item and item["issuer"] == request.user.pk and item["user"] == person.user_id:
        return request.session.pop("issued_invitation")


def _eligible(user, flow):
    role = _role(user)
    if not role or _phone(user, role) != flow["phone"] or user.username != flow["username"]:
        return False
    if role == "learner" and user.learner.course_exit == Learner.Exit.WITHDRAWN:
        return False
    access = getattr(user, "access", None)
    if not access or user.get_session_auth_hash() != flow["hash"] or access.digest != flow["generation"]:
        return False
    if flow["invite"]:
        return (bool(access.digest) and access.expires and access.expires > timezone.now()
                and constant_time_compare(access.digest, flow["invite"])
                and (user.is_active or not user.has_usable_password()))
    return (flow["mode"] == "firebase" and user.is_active and user.has_usable_password()
            and access.verified_phone == flow["phone"])


def _current(flow, lock=False):
    users = User.objects.select_for_update() if lock else User.objects
    user = users.filter(pk=flow.get("user")).first()
    return user if user and _eligible(user, flow) else None


def _flow(request):
    flow = request.session.get("access_flow")
    if (flow and flow["mode"] == settings.OTP_MODE and not otp.unavailable(request, flow["phone"])
            and flow["expires"] > timezone.now().timestamp()):
        return flow
    request.session.pop("access_flow", None)


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def start(request):
    if request.user.is_authenticated:
        return redirect("home")
    error = None
    if request.method == "POST":
        request.session.pop("access_flow", None)
        username = request.POST.get("username", "").strip()
        phone = student_phone(request.POST.get("phone", ""))
        code = request.POST.get("invite", "").strip()
        error = otp.unavailable(request, phone) if phone else "Enter a 10-digit mobile number."
        if not error and settings.OTP_MODE == "offline" and not code:
            error = "Ask the office for an invitation code for this local demo."
        if not error:
            user = User.objects.filter(username=username).first()
            flow = {"username": username, "phone": phone, "mode": settings.OTP_MODE,
                    "expires": timezone.now().timestamp() + 1800}
            if user:
                flow.update(hash=user.get_session_auth_hash(), generation=getattr(
                    getattr(user, "access", None), "digest", ""),
                    invite=_digest(user, phone, code) if code else "")
                if _eligible(user, flow):
                    flow["user"] = user.pk
            request.session["access_flow"] = flow
            return redirect("access_verify")
    return render(request, "registration/access.html", {"error": error})


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def verify(request):
    if request.user.is_authenticated:
        return redirect("home")
    flow = _flow(request)
    if not flow:
        return redirect("access")
    if flow.get("verified"):
        return redirect("access_password")
    error = None
    if request.method == "POST":
        if request.POST.get("action") == "send":
            error = otp.send(request, flow, bool(_current(flow)), session_key="access_flow")
            if not error:
                return redirect("access_verify")
        elif otp.verify(flow, request.POST.get("code", "")) and _current(flow):
            request.session.cycle_key()
            request.session["access_flow"] = {**flow, "verified": secrets.token_urlsafe(16), "handle": None}
            return redirect("access_password")
        else:
            error = "Check your invitation, username, phone and verification code or contact the office."
    offline = flow["mode"] == "offline"
    return render(request, "office/verify_phone.html", {
        "account_access": True, "last_four": flow["phone"][-4:], "error": error,
        "sent": bool(flow.get("challenge")), "offline": offline,
        "demo_code": flow.get("handle") if offline else None,
        "firebase": None if offline else settings.FIREBASE_WEB,
    })


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@transaction.atomic
def password(request):
    if request.user.is_authenticated:
        return redirect("home")
    flow = _flow(request)
    user = _current(flow, lock=True) if flow and flow.get("verified") else None
    if not user:
        messages.error(request, "Setup expired or the account changed. Start again.")
        return redirect("access")
    form = SetPasswordForm(user, request.POST if request.method == "POST" else None)
    if form.is_bound and request.POST.get("version") != flow["verified"]:
        return redirect("access_password")
    if form.is_valid():
        user.is_active = True
        form.save()
        AccountAccess.objects.filter(user=user).update(
            verified_phone=flow["phone"], verified_at=timezone.now(), digest="", expires=None)
        request.session.pop("access_flow", None)
        messages.success(request, f"Password saved. Sign in with username {user.username}.")
        return redirect("login")
    return render(request, "registration/change.html", {
        "form": form, "version": flow["verified"], "username": user.username,
    })
