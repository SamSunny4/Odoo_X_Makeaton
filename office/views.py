import hashlib
import json
import re
import urllib.error
import urllib.request
import uuid

from django.contrib import messages
from django.conf import settings
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.db.models import Q
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from academy.portraits import save_photo
from chatbox.assistant import FALLBACK_REPLY, reply_to_message
from core.access import phone_owner_conflict
from core.courses import COURSES
from .pricing import (
    additional_course_quote,
    combo_discount_paise,
    credit_accounts,
    free_cancel_hours,
    get_courses,
    get_fee_settings,
    secondary_credit_accounts,
)
from core.forms import student_phone
from . import otp
from core.models import CourseEnrolment, Learner
from core.roles import require_role, role_of

from .forms import (
    CallbackCreateForm,
    CallbackUpdateForm,
    ExtraChargeForm,
    IntakeUpdateForm,
    LearnerPayForm,
    LicenceRecordForm,
    OfflineLeadForm,
    PaymentForm,
    PublicEnquiryForm,
    RegistrationForm,
    SearchForm,
    StageActionForm,
)
from .models import Callback, Charge, Installment, LicenceRecord, Payment, SchoolRegistration, TestAttempt
from .services import (
    active_callback_count,
    add_extra_charge,
    callback_dashboard,
    close_course_records,
    close_single_course_enrolment,
    collections_overview,
    create_default_installments,
    enrol_additional_course,
    enrol_learner,
    installment_status,
    learner_enrolments,
    ledger_totals,
    licence_status,
    mark_trial,
    overdue_installment_summary,
    record_payment,
    reverse_payment,
    schedule_callback,
    update_callback_outcome,
    update_intake,
    upgrade_course_to_plus,
    void_charge,
)

PUBLIC_ALLOWED_FIELDS = frozenset(
    {"csrfmiddlewaretoken", "name", "phone", "course_code", "preferred_time", "enquiry_key"}
)
FORBIDDEN_EXTRA_FIELDS = frozenset(
    {
        "role",
        "added_credits",
        "amount_paise",
        "amount_due",
        "user",
        "id_number",
        "aadhaar",
        "aadhar",
        "licence_number",
        "license_number",
        "pan",
        "passport",
        "card_number",
        "cvv",
        "upi_id",
        "pin",
        "otp",
        "file",
        "upload",
        "document",
        "photo",
        "signature",
        "checked_by",
        "checked_at",
    }
)


def _new_request_key(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


def _reject_uploads_or_forbidden(request, allowlist=None):
    if request.FILES:
        return HttpResponseBadRequest("File uploads are disabled.")
    submitted = {key.lower() for key in request.POST.keys()}
    if allowlist is not None:
        if not submitted.issubset(allowlist):
            return HttpResponseBadRequest("Unexpected fields were rejected.")
    elif submitted & FORBIDDEN_EXTRA_FIELDS:
        return HttpResponseBadRequest("Unexpected sensitive fields were rejected.")
    return None


def _add_course_options(learner):
    if learner.stage != Learner.Stage.ENROLLED or learner.course_exit == Learner.Exit.WITHDRAWN:
        return []
    options = []
    for code in COURSES:
        try:
            options.append(additional_course_quote(learner, code))
        except ValidationError:
            continue
    return options


def _detail_context(
    request,
    learner,
    *,
    intake_form=None,
    licence_form=None,
    payment_form=None,
    learner_pay_form=None,
    extra_form=None,
    callback_form=None,
):
    is_admin = role_of(request.user) == "admin"
    from .pricing import get_course
    course = get_course(learner.course_code)
    licence = LicenceRecord.objects.filter(learner=learner).first()
    status = licence_status(licence)
    charges = list(Charge.objects.filter(learner=learner))
    payments = list(Payment.objects.filter(learner=learner))
    confirmed_payments = [p for p in payments if p.status == Payment.Status.CONFIRMED]
    demo_payments = [p for p in payments if p.status == Payment.Status.DEMO]
    reversed_payments = [p for p in payments if p.status == Payment.Status.REVERSED]
    totals = ledger_totals(learner)
    included = course["included"] if course and learner.stage == Learner.Stage.ENROLLED else 0
    enrolments = learner_enrolments(learner) if learner.stage == Learner.Stage.ENROLLED else []
    enrolment_codes = [item["course_code"] for item in enrolments if item["course_exit"] != Learner.Exit.WITHDRAWN]
    has_plus_enrolment = any(item["course_code"] == "plus" and not item["course_exit"] for item in enrolments)
    has_active_enrolment = any(item["course_exit"] == "" for item in enrolments)
    from timetable.services import instructor_choices

    context = {
        "learner": learner,
        "course": course,
        "enrolments": enrolments,
        "has_plus_enrolment": has_plus_enrolment,
        "has_active_enrolment": has_active_enrolment,
        "is_admin": is_admin,
        "licence": licence,
        "licence_status": status,
        "charges": charges,
        "payments": confirmed_payments,
        "demo_payments": demo_payments,
        "reversed_payments": reversed_payments,
        "totals": totals,
        "installment_info": installment_status(learner),
        "included_lessons": included,
        "coach_choices": instructor_choices(learner) if not is_admin and course else [],
        "entitled_lessons": included + learner.added_credits if learner.stage == Learner.Stage.ENROLLED else 0,
    }
    if is_admin:
        from academy.models import FamilyAccess
        from timetable.models import Lesson, WaitEntry
        now = timezone.now()
        closure_preview = {
            "future_lessons": Lesson.objects.filter(
                learner=learner, status__in=["booked", "needs_reschedule"], start__gt=now
            ).count(),
            "in_progress": Lesson.objects.filter(
                learner=learner, status="booked", start__lte=now, end__gt=now
            ).count(),
            "waitlist": WaitEntry.objects.filter(learner=learner).count(),
            "callbacks": Callback.objects.filter(
                learner=learner, outcome__in=Callback.ACTIVE_OUTCOMES
            ).count(),
            "family_share": FamilyAccess.objects.filter(learner=learner, expires__gt=now).exists(),
        }
        normalized_phone = student_phone(learner.phone)
        from timetable.models import InstructorProfile
        if normalized_phone:
            phone_matches = [
                other for other in Learner.objects.exclude(pk=learner.pk).order_by("name", "pk")
                if (student_phone(other.phone) or other.phone.strip()) == normalized_phone
            ]
            instructor_phone_matches = [
                prof.instructor for prof in InstructorProfile.objects.select_related("instructor").exclude(phone="")
                if student_phone(prof.phone) == normalized_phone
            ]
        else:
            phone_matches = list(Learner.objects.filter(phone=learner.phone).exclude(pk=learner.pk))
            instructor_phone_matches = []
        upcoming_lessons = list(
            Lesson.objects.filter(
                learner=learner,
                status__in=("booked", "needs_reschedule"),
                end__gt=now,
            )
            .select_related("instructor", "vehicle")
            .order_by("start", "pk")[:12]
        )
        context.update(
            {
                "closure_preview": closure_preview,
                "phone_matches": phone_matches,
                "instructor_phone_matches": instructor_phone_matches,
                "upcoming_lessons": upcoming_lessons,
                "intake_form": intake_form
                or IntakeUpdateForm(
                    enrolled=(learner.stage == Learner.Stage.ENROLLED),
                    initial={
                        "name": learner.name,
                        "phone": learner.phone,
                        "source": learner.source,
                        "course_code": learner.course_code,
                        "has_ll": learner.has_ll,
                        "preferred_time": learner.preferred_time,
                        "pickup": learner.pickup,
                        "pickup_minutes": learner.pickup_minutes,
                        "instructor_preference": learner.instructor_preference,
                        "preferred_instructor": learner.preferred_instructor_id,
                    },
                ),
                "licence_form": licence_form or LicenceRecordForm(instance=licence),
                "payment_form": payment_form
                or PaymentForm(
                    initial={
                        "paid_on": timezone.localdate(),
                        "request_key": _new_request_key("pay"),
                    }
                ),
                "extra_form": extra_form
                or ExtraChargeForm(
                    course_code=learner.course_code,
                    course_codes=enrolment_codes or [learner.course_code],
                    initial={
                        "charged_on": timezone.localdate(),
                        "request_key": _new_request_key("ext"),
                    },
                ),
                "add_course_options": _add_course_options(learner),
                "add_course_request_key": _new_request_key("enr2"),
                "upgrade_request_key": _new_request_key("upg"),
                "callback_form": callback_form
                or CallbackCreateForm(
                    initial={
                        "learner": learner.pk,
                        "reason": (
                            Callback.Reason.ENQUIRY
                            if learner.stage != Learner.Stage.ENROLLED
                            else Callback.Reason.RENEWAL
                        ),
                        "due_date": timezone.localdate(),
                        "request_key": _new_request_key("cbk"),
                    }
                ),
                "callbacks": list(
                    Callback.objects.filter(learner=learner).order_by("due_date", "pk")
                ),
                "today": timezone.localdate(),
                "enrol_request_key": _new_request_key("enr"),
            }
        )
    elif learner.stage == Learner.Stage.ENROLLED and totals["outstanding_paise"] > 0:
        whole, frac = divmod(totals["outstanding_paise"], 100)
        prefill = f"{whole}.{frac:02d}" if frac else str(whole)
        context["learner_pay_form"] = learner_pay_form or LearnerPayForm(
            initial={
                "amount": prefill,
                "mode": Payment.Mode.UPI,
                "request_key": _new_request_key("lpy"),
            }
        )
    return context


@never_cache
@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        messages.info(request, "Sign out before registering a new student.")
        return redirect("home")
    initial = {"request_key": uuid.uuid4()}
    if request.GET.get("course") in COURSES:
        initial["course_code"] = request.GET["course"]
    form = RegistrationForm(
        request.POST if request.method == "POST" else None, request.FILES or None, initial=initial,
    )
    if settings.OTP_MODE == "firebase":
        form.fields["phone"].widget.attrs["placeholder"] = "10-digit Indian mobile number"
    if form.is_bound:
        allowed = {"csrfmiddlewaretoken", *form.fields} - {"photo"}
        if (set(request.FILES) - {"photo"} or set(request.POST) - allowed
                or any(len(values) != 1 for _, values in request.POST.lists())):
            return HttpResponseBadRequest("Unexpected registration fields.")
        if form.is_valid():
            data = form.cleaned_data
            previous = SchoolRegistration.objects.filter(request_key=data["request_key"]).first()
            if previous and request.session.get("setup_registration") == previous.pk:
                return redirect("office:set_password")
            error = otp.unavailable(request, data["phone"])
            if error:
                form.add_error("phone", error)
            elif previous or _taken(data["phone"]):
                form.add_error("phone", "Cannot register this number again. Sign in or reset your password.")
            else:
                return _begin(request, data["phone"], {**data, "request_key": str(data["request_key"])})
    return render(request, "office/register.html", {"form": form}, status=400 if form.is_bound else 200)


def _taken(phone):
    return phone_owner_conflict(phone) is not None


def _discard_flow(request):
    old = request.session.pop("phone_flow", None)
    if old and old.get("photo_key"):
        cache.delete(old["photo_key"])


def _begin(request, phone, data=None):
    _discard_flow(request)
    # Keep only an opaque handle in the session until the phone number is verified.
    photo_key = None
    if data is not None:
        photo_key = f"registration-photo:{uuid.uuid4().hex}"
        cache.set(photo_key, data.pop("photo"), timeout=1800)
    request.session["phone_flow"] = {
        "phone": phone, "data": data, "mode": settings.OTP_MODE, "photo_key": photo_key,
        "expires": timezone.now().timestamp() + 1800,
    }
    return redirect("office:verify_phone")


@never_cache
@require_http_methods(["GET", "POST"])
def forgot_password(request):
    if request.user.is_authenticated:
        return redirect("home")
    error = None
    if request.method == "POST":
        phone = student_phone(request.POST.get("phone", ""))
        error = otp.unavailable(request, phone) if phone else "Enter a 10-digit phone number."
        if not error:
            return _begin(request, phone)
    return render(request, "office/forgot_password.html", {
        "error": error, "offline": settings.OTP_MODE == "offline",
    })


def _student(phone):
    registration = SchoolRegistration.objects.select_related("learner__user").filter(
        learner__phone=phone, learner__user__username=phone,
        learner__user__is_staff=False, learner__user__is_superuser=False,
    ).exclude(learner__course_exit=Learner.Exit.WITHDRAWN).first()
    if registration and role_of(registration.learner.user) == "learner":
        return registration
    return None


def _create_registration(data, photo, enquiry_id=None):
    if _taken(data["phone"]) or SchoolRegistration.objects.filter(request_key=data["request_key"]).exists():
        return None
    try:
        with transaction.atomic():
            user = User.objects.create_user(username=data["phone"], password=None)
    except IntegrityError:
        return None
    user.groups.add(Group.objects.get_or_create(name="learner")[0])
    # Reuse only this browser's own unconverted request after phone verification.
    # Never attach a walk-in, an enrolled account or another family's record by phone.
    learner = Learner.objects.filter(
        pk=enquiry_id, phone=data["phone"], course_exit="",
        source=Learner.Source.WEB, stage=Learner.Stage.ENQUIRY,
        user__isnull=True, registration__isnull=True, licence_record__isnull=True,
    ).first()
    if learner is None:
        learner = Learner(phone=data["phone"], source=Learner.Source.WEB)
    learner.user = user
    learner.has_ll = data["has_ll"] == "yes"
    learner.name = data["name"]
    learner.course_code = data["course_code"]
    for field in ("preferred_time", "pickup", "instructor_preference"):
        if data[field]:
            setattr(learner, field, data[field])
    learner.save()
    save_photo(learner, photo)
    registration = SchoolRegistration.objects.create(
        learner=learner, state=data["state"], request_key=data["request_key"]
    )
    return registration


@transaction.atomic
def _finish_verification(request, flow):
    reset = flow["data"] is None
    photo = cache.get(flow["photo_key"]) if flow.get("photo_key") else None
    _discard_flow(request)
    if not reset and not photo:
        messages.error(request, "Your photo expired. Select it again to register.")
        return redirect("office:register")
    registration = _student(flow["phone"]) if reset else _create_registration(
        flow["data"], photo, request.session.pop("web_enquiry", None)
    )
    if not registration:
        messages.error(request, "Unable to continue. Sign in or contact the office.")
        return redirect("login")
    request.session.cycle_key()
    request.session.update({
        "setup_registration": registration.pk, "setup_expires": timezone.now().timestamp() + 1800,
        "setup_hash": registration.learner.user.get_session_auth_hash(),
        "setup_phone": flow["phone"], "setup_mode": flow["mode"], "setup_reset": reset,
    })
    return redirect("office:set_password")


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def verify_phone(request):
    if request.user.is_authenticated:
        return redirect("home")
    flow = request.session.get("phone_flow")
    if (not flow or flow["mode"] != settings.OTP_MODE or otp.unavailable(request, flow["phone"])
            or timezone.now().timestamp() >= flow["expires"]):
        _discard_flow(request)
        messages.info(request, "Start registration or password recovery again.")
        return redirect("login")
    reset = flow["data"] is None
    offline = flow["mode"] == "offline"
    error = None
    if request.method == "POST":
        if request.POST.get("action") == "send":
            error = otp.send(request, flow, not reset or bool(_student(flow["phone"])))
            if not error:
                return redirect("office:verify_phone")
        elif otp.verify(flow, request.POST.get("code", "")):
            return _finish_verification(request, flow)
        else:
            error = "Invalid or expired code. Check the digits or request a new code."
    return render(request, "office/verify_phone.html", {
        "reset": reset, "last_four": flow["phone"][-4:], "error": error,
        "sent": bool(flow.get("challenge")), "offline": offline,
        "demo_code": flow.get("handle") if offline else None,
        "firebase": None if offline else settings.FIREBASE_WEB,
    })


def _clear_setup(request):
    for key in ("registration", "expires", "hash", "phone", "mode", "reset"):
        request.session.pop("setup_" + key, None)


@sensitive_post_parameters("new_password1", "new_password2")
@never_cache
@require_http_methods(["GET", "POST"])
def set_password(request):
    if request.user.is_authenticated:
        return redirect("home")
    registration_id = request.session.get("setup_registration")
    phone = request.session.get("setup_phone")
    if (not registration_id or request.session.get("setup_mode") != settings.OTP_MODE
            or not phone or otp.unavailable(request, phone)
            or timezone.now().timestamp() >= request.session.get("setup_expires", 0)):
        _clear_setup(request)
        messages.info(request, "Password setup expired. Use Forgot password to verify your number again.")
        return redirect("login")
    registration = _student(phone)
    if (not registration or registration.pk != registration_id
            or registration.learner.user.get_session_auth_hash() != request.session.get("setup_hash")):
        _clear_setup(request)
        return redirect("login")
    user = registration.learner.user
    form = SetPasswordForm(user, request.POST if request.method == "POST" else None)
    if form.is_bound:
        if request.POST.get("registration_key") != str(registration.request_key):
            return HttpResponseBadRequest("Registration changed. Reload the password page.")
        if form.is_valid():
            with transaction.atomic():
                user.refresh_from_db(from_queryset=User.objects.select_for_update())
                if user.get_session_auth_hash() != request.session["setup_hash"] or not _student(phone):
                    _clear_setup(request)
                    return redirect("login")
                form.save()
            _clear_setup(request)
            messages.success(request, "Password saved. Sign in with your phone number to track registration.")
            return redirect("login")
    return render(request, "office/set_password.html", {
        "reset": request.session.get("setup_reset"),
        "form": form, "registration_key": registration.request_key, "last_four": user.username[-4:],
    })


def _tel_href(phone):
    cleaned = re.sub(r"[^\d+]", "", phone or "")
    if cleaned.count("+") > 1 or ("+" in cleaned and not cleaned.startswith("+")):
        cleaned = cleaned.replace("+", "")
    return cleaned or "+910000000000"


@require_safe
def landing(request):
    phone = _tel_href(settings.SCHOOL_PHONE)
    if phone in {"0000000000", "+910000000000"}:
        phone = ""
    live_courses = get_courses()
    selected = request.GET.get("course")
    initial = {"course_code": selected} if selected in live_courses else {}
    return render(
        request,
        "office/landing.html",
        {
            "courses": live_courses,
            "combo_discount_paise": combo_discount_paise(),
            "free_cancel_hours": free_cancel_hours(),
            "enquiry_key": uuid.uuid4(),
            "enquiry_form": PublicEnquiryForm(initial=initial),
            "ai_calling_enabled": settings.AI_CALLING_ENABLED,
            "school_phone": settings.SCHOOL_PHONE,
            "school_phone_href": phone,
        },
    )


@require_POST
def enquiry(request):
    rejected = _reject_uploads_or_forbidden(request, allowlist=PUBLIC_ALLOWED_FIELDS)
    if rejected is not None:
        return rejected

    form = PublicEnquiryForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "office/landing.html",
            {"courses": get_courses(), "free_cancel_hours": free_cancel_hours(), "enquiry_key": uuid.uuid4(), "enquiry_form": form},
            status=400,
        )

    try:
        key = "web:" + uuid.UUID(request.POST.get("enquiry_key") or str(uuid.uuid4())).hex
    except ValueError:
        return HttpResponseBadRequest("Reload the enquiry form and try again.")
    with transaction.atomic():
        if not Callback.objects.filter(request_key=key).exists():
            data = form.cleaned_data
            phone = student_phone(data["phone"]) or data["phone"]
            learner = Learner.objects.create(
                name=data["name"], phone=phone, course_code=data["course_code"],
                preferred_time=data["preferred_time"], source=Learner.Source.WEB,
                stage=Learner.Stage.ENQUIRY,
            )
            schedule_callback(learner.pk, Callback.Reason.ENQUIRY, timezone.localdate(), key)
            request.session["web_enquiry"] = learner.pk
    messages.success(
        request,
        "Enquiry received. Our office will follow up using your fictional contact details.",
    )
    return redirect("office:landing")


@require_POST
def chat(request):
    if len(request.body) > 16_384:
        return JsonResponse({"error": "Payload too large"}, status=413)
    try:
        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON body"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "JSON object required"}, status=400)

    message = payload.get("message", "")
    state = payload.get("state")
    if not isinstance(message, str) or (state is not None and not isinstance(state, dict)):
        return JsonResponse({"error": "Invalid message or state"}, status=400)

    def save_lead(lead):
        phone = student_phone(lead["phone"]) or lead["phone"]
        fingerprint = json.dumps(
            {
                "name": lead["name"].strip().lower(),
                "phone": phone,
                "course_code": lead["course_code"],
                "preferred_time": lead["preferred_time"],
                "day": timezone.localdate().isoformat(),
            },
            sort_keys=True,
        )
        key = "chat:" + hashlib.sha256(fingerprint.encode()).hexdigest()[:48]
        with transaction.atomic():
            existing = Callback.objects.filter(request_key=key).select_related("learner").first()
            if existing:
                request.session["web_enquiry"] = existing.learner_id
                return
            learner = Learner.objects.create(
                name=lead["name"],
                phone=phone,
                course_code=lead["course_code"],
                preferred_time=lead["preferred_time"],
                has_ll=bool(lead.get("has_ll")),
                source=Learner.Source.WEB,
                stage=Learner.Stage.ENQUIRY,
            )
            schedule_callback(
                learner.pk,
                Callback.Reason.ENQUIRY,
                timezone.localdate(),
                key,
                note="Captured via website chatbox",
            )
            request.session["web_enquiry"] = learner.pk

    from ai_calling import receptionist
    from office import ai_brain

    fees = get_fee_settings()
    result = reply_to_message(
        message, state, on_save_lead=save_lead, courses=get_courses(),
        extra_paise=fees["extra_lesson_paise"], cancel_hours=fees["free_cancel_hours"],
        combo_paise=fees["combo_discount_paise"],
    )
    result["engine"] = "Python guide"
    raw_history = payload.get("history")
    history = []
    if isinstance(raw_history, list):
        for item in raw_history[-10:]:
            if (
                isinstance(item, dict)
                and item.get("role") in ("user", "assistant")
                and isinstance(item.get("content"), str)
                and not receptionist.sensitive(item["content"])
            ):
                history.append({"role": item["role"], "content": item["content"][:500]})

    if (
        settings.AI_CALLING_ENABLED
        and not result.get("blocked")
        and not (result.get("state") or {}).get("flow")
        and not (isinstance(state, dict) and state.get("flow"))
        and ai_brain.should_use_gemini(
            message,
            python_reply=result.get("reply"),
            mode="chat",
            has_history=bool(history),
        )
    ):
        if not receptionist.sensitive(message):
            convo = history + [{"role": "user", "content": message.strip()[:500]}]
            try:
                raw_ai = _call_gemini(
                    settings.GEMINI_API_KEY,
                    settings.GEMINI_MODEL,
                    ai_brain.build_system_prompt(mode="chat"),
                    convo,
                )
                parsed = ai_brain.parse_gemini_response(raw_ai)
                if parsed["reply"] and not receptionist.sensitive(parsed["reply"]):
                    result["reply"] = parsed["reply"]
                    result["engine"] = "Gemini AI"
                    if parsed["suggestions"]:
                        result["suggestions"] = parsed["suggestions"]
            except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError, OSError):
                # Fall back seamlessly to the Python rule engine reply already in result["reply"].
                result["engine"] = "Python fallback"
    return JsonResponse(result)


def _call_gemini(key, model, system_prompt, history):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [
            {
                "role": "model" if item["role"] == "assistant" else "user",
                "parts": [{"text": item["content"]}],
            }
            for item in history[-12:]
        ],
        "generationConfig": {
            "maxOutputTokens": 380,
            "temperature": 0.35,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parts = data["candidates"][0]["content"]["parts"]
    return " ".join(p.get("text", "") for p in parts if not p.get("thought")).strip()


@require_POST
def ai_call(request):
    if not settings.AI_CALLING_ENABLED:
        return JsonResponse(
            {
                "error": "AI calling API is not configured. Call the school directly.",
                "fallback_phone": settings.SCHOOL_PHONE,
            },
            status=503,
        )
    if len(request.body) > 16_384:
        return JsonResponse({"error": "Payload too large"}, status=413)
    try:
        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON body"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "JSON object required"}, status=400)

    from ai_calling import receptionist

    action = payload.get("action", "turn")
    if action == "save_lead":
        name = (payload.get("name") or "").strip()[:100]
        raw_phone = str(payload.get("phone") or "").strip()
        phone = student_phone(raw_phone)
        course_code = str(payload.get("course_code") or "")
        preferred_time = str(payload.get("preferred_time") or "")
        has_ll = bool(payload.get("has_ll"))
        if not name or not phone or course_code not in COURSES:
            return JsonResponse({"error": "Enter your name, a 10-digit phone, and a course."}, status=400)
        if preferred_time not in ("Morning", "Afternoon", "Evening"):
            return JsonResponse({"error": "Choose Morning, Afternoon, or Evening."}, status=400)
        fingerprint = json.dumps(
            {
                "name": name.lower(),
                "phone": phone,
                "course_code": course_code,
                "preferred_time": preferred_time,
                "day": timezone.localdate().isoformat(),
            },
            sort_keys=True,
        )
        key = "aicall:" + hashlib.sha256(fingerprint.encode()).hexdigest()[:48]
        with transaction.atomic():
            existing = Callback.objects.filter(request_key=key).first()
            if existing:
                request.session["web_enquiry"] = existing.learner_id
            else:
                learner = Learner.objects.create(
                    name=name,
                    phone=phone,
                    course_code=course_code,
                    preferred_time=preferred_time,
                    has_ll=has_ll,
                    source=Learner.Source.CALL,
                    stage=Learner.Stage.ENQUIRY,
                )
                schedule_callback(
                    learner.pk,
                    Callback.Reason.ENQUIRY,
                    timezone.localdate(),
                    key,
                    note="Captured via website AI voice receptionist",
                )
                request.session["web_enquiry"] = learner.pk
        return JsonResponse({"saved": True})

    message = payload.get("message", "")
    raw_history = payload.get("history") or []
    if not isinstance(message, str) or not isinstance(raw_history, list):
        return JsonResponse({"error": "Invalid message or history"}, status=400)
    message = message.strip()[:600]
    if not message:
        return JsonResponse({"error": "Please speak or type a question."}, status=400)

    history = []
    for item in raw_history[-12:]:
        if (
            isinstance(item, dict)
            and item.get("role") in ("user", "assistant")
            and isinstance(item.get("content"), str)
        ):
            history.append({"role": item["role"], "content": item["content"][:600]})

    from office import ai_brain

    blocked = False
    engine = "Local guide"
    extracted_lead = {}
    suggestions = []
    ready_to_save = False
    if receptionist.sensitive(message):
        reply = receptionist.PRIVATE
        blocked = True
        engine = "Privacy guard"
    else:
        python_reply = receptionist.quick_reply(message, history, faq=ai_brain.voice_faq())
        use_gemini = ai_brain.should_use_gemini(
            message,
            python_reply=python_reply,
            mode="call",
            has_history=bool(history),
        )
        reply = python_reply
        if use_gemini:
            convo = history + [{"role": "user", "content": message}]
            try:
                raw_ai = _call_gemini(
                    settings.GEMINI_API_KEY,
                    settings.GEMINI_MODEL,
                    ai_brain.build_system_prompt(mode="call"),
                    convo,
                )
                parsed = ai_brain.parse_gemini_response(raw_ai)
                if parsed["reply"] and not receptionist.sensitive(parsed["reply"]):
                    reply = parsed["reply"]
                    extracted_lead = parsed["extracted_lead"]
                    suggestions = parsed["suggestions"]
                    ready_to_save = parsed["ready_to_save"]
                    engine = "Gemini AI"
                else:
                    reply = python_reply or receptionist.HANDOFF
                    engine = "Python fallback" if python_reply else "Office handoff"
            except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError, OSError):
                reply = python_reply or receptionist.HANDOFF
                engine = "Python fallback" if python_reply else "Office handoff"
        history = (history + [
            {"role": "user", "content": message},
            {"role": "assistant", "content": reply},
        ])[-12:]

    fields = ai_brain.merge_lead_fields(receptionist.draft(history), extracted_lead)
    required_keys = ("name", "phone", "course_code", "preferred_time", "has_ll")
    if all(key in fields for key in required_keys):
        ready_to_save = True
    return JsonResponse(
        {
            "reply": reply,
            "engine": engine,
            "blocked": blocked,
            "history": history,
            "fields": fields,
            "suggestions": suggestions or ai_brain.default_suggestions(reply),
            "ready_to_save": ready_to_save,
            "fallback_phone": settings.SCHOOL_PHONE,
        }
    )


def _index_rows(learners):
    courses = get_courses()
    learners = learners.select_related("registration")
    licence_map = {
        rec.learner_id: rec
        for rec in LicenceRecord.objects.filter(learner__in=learners)
    }
    today = timezone.localdate()
    return [
        {
            "learner": learner,
            "course_label": courses.get(learner.course_code, {}).get(
                "label", learner.course_code
            ),
            "totals": ledger_totals(learner),
            "licence_status": licence_status(licence_map.get(learner.pk), today=today),
        }
        for learner in learners
    ]


@require_role("admin")
@require_http_methods(["GET", "POST"])
def index(request):
    learners = Learner.objects.all().order_by("-created_at", "-pk")
    search_query = ""
    search_form = SearchForm()

    if request.method == "POST":
        rejected = _reject_uploads_or_forbidden(request)
        if rejected is not None:
            return rejected
        search_form = SearchForm(request.POST)
        if search_form.is_valid():
            search_query = search_form.cleaned_data["q"]
            if search_query:
                learners = learners.filter(
                    Q(name__icontains=search_query) | Q(phone__icontains=search_query)
                )
        else:
            return render(
                request,
                "office/index.html",
                {
                    "rows": [],
                    "search_form": search_form,
                    "lead_form": OfflineLeadForm(),
                    "search_active": True,
                    "url_search_ignored": bool(request.GET.get("q")),
                    "index_stats": _index_stats(),
                },
                status=400,
            )

    return render(
        request,
        "office/index.html",
        {
            "rows": _index_rows(learners),
            "search_form": search_form,
            "lead_form": OfflineLeadForm(),
            "search_active": bool(search_query),
            "url_search_ignored": bool(request.GET.get("q")),
            "index_stats": _index_stats(),
        },
    )


@require_role("admin")
@require_POST
def lead_create(request):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected
    if "stage" in request.POST or "added_credits" in request.POST:
        return HttpResponseBadRequest("Unexpected fields were rejected.")

    form = OfflineLeadForm(request.POST)
    if not form.is_valid():
        learners = Learner.objects.all().order_by("-created_at", "-pk")
        return render(
            request,
            "office/index.html",
            {
                "rows": _index_rows(learners),
                "search_form": SearchForm(),
                "lead_form": form,
                "search_active": False,
                "url_search_ignored": False,
                "index_stats": _index_stats(),
            },
            status=400,
        )

    learner = Learner.objects.create(
        name=form.cleaned_data["name"],
        phone=form.cleaned_data["phone"],
        source=form.cleaned_data["source"],
        stage=Learner.Stage.ENQUIRY,
        course_code=form.cleaned_data["course_code"],
        has_ll=form.cleaned_data["has_ll"],
        preferred_time=form.cleaned_data["preferred_time"],
        pickup=form.cleaned_data["pickup"],
        instructor_preference=form.cleaned_data["instructor_preference"],
    )
    messages.success(request, "Offline enquiry recorded.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin", "learner")
@require_safe
@never_cache
def detail(request, learner_id):
    records = Learner.objects.all()
    if role_of(request.user) == "learner":
        records = records.filter(user=request.user)
    learner = get_object_or_404(records, pk=learner_id)
    context = _detail_context(request, learner)
    if context["is_admin"]:
        from core.access import take_invitation
        context["invitation"] = take_invitation(request, learner)
    return render(request, "office/detail.html", context)


@require_role("admin")
@require_POST
@transaction.atomic
def close_course(request, learner_id):
    learner = get_object_or_404(Learner.objects.select_for_update(), pk=learner_id)
    reason = request.POST.get("reason")
    if reason not in Learner.Exit.values or request.POST.get("confirm") != "yes":
        return HttpResponseBadRequest("Choose a reason and confirm permanent photo deletion.")
    if reason == Learner.Exit.COMPLETED and learner.stage != Learner.Stage.ENROLLED:
        return HttpResponseBadRequest("Only an enrolled learner can complete a course.")
    summary = close_course_records(learner.pk, reason, actor=request.user)
    if summary.get("photo_kept"):
        messages.success(request, "Primary course completed. Passport photo and waitlist kept for the remaining active course.")
    else:
        messages.success(request, "Course closed. The passport photo has been deleted and share links/waitlists cleared.")
    if summary["cancelled_future"]:
        messages.info(request, f"{summary['cancelled_future']} future lesson(s) released without charge.")
    if summary["review_in_progress"]:
        messages.warning(request, f"{summary['review_in_progress']} lesson in progress routed to office outcome review.")
    if summary["callbacks_closed"]:
        messages.info(request, f"{summary['callbacks_closed']} open callback(s) closed.")
    if reason == Learner.Exit.COMPLETED and learner.lessons.filter(status__in=["booked", "needs_reschedule"]).exists():
        messages.warning(request, "Review remaining reservations in the timetable.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
def intake_update(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected
    if "stage" in request.POST:
        return HttpResponseBadRequest("Unexpected fields were rejected.")

    learner = get_object_or_404(Learner, pk=learner_id)
    form = IntakeUpdateForm(request.POST, enrolled=(learner.stage == Learner.Stage.ENROLLED))
    if (
        learner.stage == Learner.Stage.ENROLLED
        and request.POST.get("course_code")
        and request.POST.get("course_code") != learner.course_code
    ):
        form.is_valid()
        form.add_error("course_code", "Course and stage cannot change after enrolment.")
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, intake_form=form),
            status=400,
        )
    if not form.is_valid():
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, intake_form=form),
            status=400,
        )

    try:
        intake_kwargs = dict(
            has_ll=form.cleaned_data["has_ll"],
            preferred_time=form.cleaned_data["preferred_time"],
            pickup=form.cleaned_data["pickup"],
            instructor_preference=form.cleaned_data["instructor_preference"],
            course_code=form.cleaned_data.get("course_code") or None,
            pickup_minutes=form.cleaned_data.get("pickup_minutes"),
            name=form.cleaned_data.get("name") or None,
            phone=form.cleaned_data.get("phone") or None,
            source=form.cleaned_data.get("source") or None,
        )
        if "preferred_instructor" in request.POST:
            intake_kwargs["preferred_instructor"] = form.cleaned_data.get("preferred_instructor")
        update_intake(learner.pk, **intake_kwargs)
    except ValidationError as exc:
        if hasattr(exc, "error_dict"):
            for field_name, errors in exc.error_dict.items():
                target = field_name if field_name in form.fields else None
                for error in errors:
                    form.add_error(target, error)
        else:
            form.add_error("course_code", exc.messages[0])
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, intake_form=form),
            status=400,
        )
    messages.success(request, "Learner intake details updated.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
def stage_action(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner, pk=learner_id)
    form = StageActionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Invalid stage request.")
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner),
            status=400,
        )

    action = form.cleaned_data["action"]
    try:
        if action == "mark_trial":
            _, changed = mark_trial(learner.pk)
            if changed:
                messages.success(
                    request, "Trial requested. No lesson credit or charge was created."
                )
            else:
                messages.info(request, "Learner is already marked as trial requested.")
        else:
            _, _, created = enrol_learner(
                learner.pk,
                request_key=form.cleaned_data["request_key"],
                actor=request.user,
            )
            if created:
                messages.success(
                    request, "Learner enrolled with one initial server-priced charge."
                )
            else:
                messages.info(
                    request, "Learner is already enrolled; no duplicate charge was created."
                )
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner),
            status=400,
        )

    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
def additional_course_enrol(request, learner_id):
    from .validators import validate_request_key

    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected
    learner = get_object_or_404(Learner, pk=learner_id)
    course_code = (request.POST.get("course_code") or "").strip()
    try:
        key = validate_request_key(request.POST.get("request_key", ""))
        enrolment, charge, created = enrol_additional_course(
            learner.pk,
            course_code,
            request_key=key,
            actor=request.user,
        )
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        if created:
            messages.success(
                request,
                f"Added {enrolment.get_course_code_display()} to {learner.name}'s account ({charge.label}).",
            )
        else:
            messages.info(request, "Duplicate course enrolment request ignored.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
def enrolment_close(request, learner_id, enrolment_id):
    reason = request.POST.get("reason", "")
    if reason not in Learner.Exit.values or request.POST.get("confirm") != "yes":
        return HttpResponseBadRequest("Choose a reason and confirm closing this course.")
    try:
        summary = close_single_course_enrolment(
            learner_id, enrolment_id, reason, actor=request.user
        )
    except (Learner.DoesNotExist, CourseEnrolment.DoesNotExist):
        messages.error(request, "Course enrolment not found.")
        return redirect("office:index")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(request, "Course enrolment closed. Other active courses remain open.")
        if summary.get("cancelled_future"):
            messages.info(request, f"{summary['cancelled_future']} future lesson(s) released without charge.")
        if summary.get("review_in_progress"):
            messages.warning(request, f"{summary['review_in_progress']} lesson in progress routed to office outcome review.")
    return redirect("office:detail", learner_id=learner_id)


@require_role("admin")
@require_POST
def course_upgrade(request, learner_id):
    from .validators import validate_request_key

    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected
    learner = get_object_or_404(Learner, pk=learner_id)
    raw_enr = (request.POST.get("enrolment_id") or "").strip()
    enrolment_id = int(raw_enr) if raw_enr.isdecimal() and len(raw_enr) <= 18 else None
    try:
        key = validate_request_key(request.POST.get("request_key", ""))
        _, charge, created = upgrade_course_to_plus(
            learner.pk,
            enrolment_id=enrolment_id,
            request_key=key,
            actor=request.user,
        )
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        if created:
            msg = "Upgraded Car Learner to Car + Licence."
            if charge:
                from core.templatetags.core_money import rupees
                msg += f" Difference billed: {rupees(charge.amount_paise)}."
            messages.success(request, msg)
        else:
            messages.info(request, "Duplicate upgrade request ignored.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
@transaction.atomic
def licence_update(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner, pk=learner_id)
    instance = LicenceRecord.objects.filter(learner=learner).first()
    form = LicenceRecordForm(request.POST, instance=instance)
    reserved = learner.lessons.filter(purpose="test", status__in=["booked", "needs_reschedule"]).first()
    if form.is_valid():
        if learner.course_exit == Learner.Exit.WITHDRAWN and form.cleaned_data["test_result"] != "pending":
            form.add_error("test_result", "Cannot record a test result for a withdrawn learner.")
        elif reserved:
            if form.cleaned_data["test_date"] != timezone.localdate(reserved.start):
                form.add_error("test_date", "Move or release the test reservation in the timetable first.")
            elif not form.cleaned_data["ll_issue_date"] or any(
                w["code"] in ("early_test", "test_after_expiry") for w in licence_status(form.instance)["warnings"]
            ):
                form.add_error("ll_issue_date", "The licence must cover the reserved test.")
            elif form.cleaned_data["test_result"] != "pending" and (reserved.change_pending or reserved.status != "booked"):
                form.add_error("test_result", "Resolve the unconfirmed test booking first.")
            elif form.cleaned_data["test_result"] != "pending" and reserved.end > timezone.now():
                form.add_error("test_result", "Record the result after the reserved test ends.")
    if not form.is_valid():
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, licence_form=form),
            status=400,
        )

    record = form.save(commit=False)
    record.learner = learner
    record.checked_by = request.user
    record.checked_at = timezone.now()
    record.save()
    if record.test_result == LicenceRecord.TestResult.PASS:
        secondary_plus = learner.enrolments.filter(
            course_code="plus", is_primary=False
        ).exclude(course_exit=Learner.Exit.WITHDRAWN).first()
        if secondary_plus:
            close_single_course_enrolment(
                learner.pk, secondary_plus.pk, Learner.Exit.COMPLETED, actor=request.user
            )
            practice = learner.lessons.filter(enrolment=secondary_plus)
        else:
            close_course_records(learner.pk, Learner.Exit.COMPLETED, actor=request.user)
            practice = learner.lessons.exclude(enrolment__is_primary=False)
        if practice.filter(purpose="practice", status__in=["booked", "needs_reschedule"]).exists():
            messages.warning(request, "Test passed — review remaining practice bookings in the timetable.")
        if not secondary_plus and learner.course_code != "plus":
            from timetable.services import _credit_totals
            unused = _credit_totals(learner)["unused"]
            if unused > 0:
                messages.warning(request, f"Course closed with {unused} unused practice credit(s) remaining.")
    if record.test_date and record.test_result != LicenceRecord.TestResult.PENDING:
        if reserved:
            reserved.status = "cancelled" if record.test_result == "absent" else "completed"
            reserved.completed_at = timezone.now() if reserved.status == "completed" else None
            if reserved.status == "completed":
                profile = getattr(reserved.instructor, "profile", None)
                reserved.instructor_rate_paise = getattr(profile, "hourly_paise", 0) or 0
            reserved.resolved_by = request.user
            reserved.save()
            if reserved.status == "completed":
                from academy.operations import match_fines_for_lesson
                match_fines_for_lesson(reserved)
        if record.test_result in ("fail", "absent"):
            schedule_callback(learner.pk, Callback.Reason.ENQUIRY, timezone.localdate(),
                              f"retest:{learner.pk}:{record.test_date}",
                              note="Offer extra practice and arrange a retest.", actor=request.user)
        TestAttempt.objects.update_or_create(
            learner=learner, test_date=record.test_date, defaults={"result": record.test_result},
        )
    messages.success(request, "Document checklist and licence dates updated.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
def payment_reverse(request, payment_id):
    payment = get_object_or_404(Payment, pk=payment_id)
    try:
        reverse_payment(payment.pk, request.POST.get("reason", ""), request.user)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(request, "Payment reversed and excluded from collections and balance.")
    return redirect("office:detail", learner_id=payment.learner_id)


@require_role("admin")
@require_POST
def charge_void(request, charge_id):
    charge = get_object_or_404(Charge, pk=charge_id)
    try:
        void_charge(charge.pk, request.POST.get("reason", ""), request.user)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    else:
        messages.success(request, "Charge voided and excluded from totals.")
    return redirect("office:detail", learner_id=charge.learner_id)


@require_role("admin")
@require_POST
def payment_create(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner, pk=learner_id)
    form = PaymentForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, payment_form=form),
            status=400,
        )

    try:
        _, created = record_payment(
            learner.pk,
            amount_paise=form.cleaned_data["amount"],
            mode=form.cleaned_data["mode"],
            paid_on=form.cleaned_data["paid_on"],
            request_key=form.cleaned_data["request_key"],
            actor=request.user,
        )
    except ValidationError as exc:
        form.add_error(None, exc.messages[0])
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, payment_form=form),
            status=400,
        )

    if created:
        messages.success(request, "Payment recorded.")
    else:
        messages.info(request, "Duplicate payment submission ignored.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("learner")
@require_POST
def learner_pay(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner.objects.filter(user=request.user), pk=learner_id)
    form = LearnerPayForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, learner_pay_form=form),
            status=400,
        )

    try:
        payment, created = record_payment(
            learner.pk,
            amount_paise=form.cleaned_data["amount"],
            mode=form.cleaned_data["mode"],
            paid_on=timezone.localdate(),
            request_key=form.cleaned_data["request_key"],
            actor=request.user,
            status=Payment.Status.DEMO,
            allow_withdrawn=False,
        )
    except ValidationError as exc:
        form.add_error(None, exc.messages[0])
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, learner_pay_form=form),
            status=400,
        )

    if created:
        whole, frac = divmod(payment.amount_paise, 100)
        amt = f"₹{whole:,}.{frac:02d}" if frac else f"₹{whole:,}"
        messages.info(
            request,
            f"Simulated demo checkout of {amt} ({payment.get_mode_display()}) logged. "
            "No real money was charged, and your balance and school collections are unchanged until the office confirms payment.",
        )
    else:
        messages.info(request, "Duplicate demo checkout ignored.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
def extra_create(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner, pk=learner_id)
    enrolments = learner_enrolments(learner)
    enrolment_codes = [item["course_code"] for item in enrolments if item["course_exit"] != Learner.Exit.WITHDRAWN] or [learner.course_code]
    selected_course = (request.POST.get("course_code") or "").strip() or learner.course_code
    was_completed = learner.course_exit == Learner.Exit.COMPLETED
    form = ExtraChargeForm(request.POST, course_code=learner.course_code, course_codes=enrolment_codes)
    if not form.is_valid():
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, extra_form=form),
            status=400,
        )

    try:
        _, created = add_extra_charge(
            learner.pk,
            kind=form.cleaned_data["kind"],
            charged_on=form.cleaned_data["charged_on"],
            request_key=form.cleaned_data["request_key"],
            actor=request.user,
            course_code=form.cleaned_data.get("course_code") or selected_course,
        )
    except ValidationError as exc:
        form.add_error(None, exc.messages[0])
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, extra_form=form),
            status=400,
        )

    if created:
        if was_completed:
            messages.success(request, "Add-on charge recorded, 1 credit added, and course reopened for booking.")
        else:
            messages.success(request, "Add-on charge recorded and 1 lesson credit added.")
    else:
        messages.info(request, "Duplicate add-on submission ignored.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_POST
def installment_action(request, learner_id):
    from datetime import date
    from decimal import Decimal, InvalidOperation

    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner, pk=learner_id)
    if learner.stage != Learner.Stage.ENROLLED or learner.course_exit == Learner.Exit.WITHDRAWN:
        messages.error(request, "Installment schedules apply only to active enrolled learners.")
        return redirect("office:detail", learner_id=learner.pk)

    action = request.POST.get("action", "")
    if action == "generate_default":
        try:
            created = create_default_installments(learner, actor=request.user, replace=True)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request, f"Generated {len(created)} installment milestone(s).")
        return redirect("office:detail", learner_id=learner.pk)

    if action == "delete":
        inst_id = request.POST.get("installment_id", "")
        if not inst_id.isdecimal() or len(inst_id) > 18:
            return HttpResponseBadRequest("Invalid installment ID.")
        deleted, _ = Installment.objects.filter(pk=int(inst_id), learner=learner).delete()
        if deleted:
            messages.success(request, "Installment milestone removed.")
        else:
            messages.error(request, "Installment milestone not found.")
        return redirect("office:detail", learner_id=learner.pk)

    if action == "add":
        label = (request.POST.get("label") or "").strip()[:80]
        raw_amount = (request.POST.get("amount") or "").strip()
        raw_due = (request.POST.get("due_date") or "").strip()
        raw_lesson = (request.POST.get("before_lesson") or "").strip()
        if not label:
            messages.error(request, "Enter a milestone label.")
            return redirect("office:detail", learner_id=learner.pk)
        try:
            amount_inr = Decimal(raw_amount)
            amount_paise = int((amount_inr * 100).quantize(Decimal("1")))
        except (InvalidOperation, ValueError):
            messages.error(request, "Enter a valid positive INR amount.")
            return redirect("office:detail", learner_id=learner.pk)
        if amount_paise <= 0 or amount_paise > 100000000:
            messages.error(request, "Enter a valid positive INR amount.")
            return redirect("office:detail", learner_id=learner.pk)
        try:
            due_date = date.fromisoformat(raw_due)
        except ValueError:
            messages.error(request, "Enter a valid due date.")
            return redirect("office:detail", learner_id=learner.pk)
        before_lesson = None
        if raw_lesson:
            if not raw_lesson.isdecimal() or not 1 <= int(raw_lesson) <= 100:
                messages.error(request, "Lesson milestone must be between 1 and 100.")
                return redirect("office:detail", learner_id=learner.pk)
            before_lesson = int(raw_lesson)
        Installment.objects.create(
            learner=learner,
            course_code=(request.POST.get("course_code") or "").strip()[:12],
            label=label,
            amount_paise=amount_paise,
            due_date=due_date,
            before_lesson=before_lesson,
            created_by=request.user,
        )
        messages.success(request, "Installment milestone added.")
        return redirect("office:detail", learner_id=learner.pk)

    return HttpResponseBadRequest("Unknown installment action.")


@require_role("admin")
@require_safe
def collections(request):
    context = collections_overview()
    overdue_info = overdue_installment_summary()
    for row in context["unpaid_learners"]:
        row["overdue_paise"] = overdue_info["by_learner"].get(row["learner"].pk, 0)
    context["overdue_installments"] = overdue_info
    context["actionable_callbacks"] = active_callback_count()
    return render(request, "office/collections.html", context)


def _index_stats():
    return {
        "total": Learner.objects.count(),
        "leads": Learner.objects.exclude(stage=Learner.Stage.ENROLLED).count(),
        "enrolled": Learner.objects.filter(stage=Learner.Stage.ENROLLED).count(),
        "actionable_callbacks": active_callback_count(),
    }


def _callbacks_context(create_form=None):
    data = callback_dashboard()
    data["create_form"] = create_form or CallbackCreateForm(
        initial={
            "due_date": timezone.localdate(),
            "request_key": _new_request_key("cbk"),
        }
    )
    data["outcome_choices"] = Callback.Outcome.choices
    return data


@require_role("admin")
@require_safe
def callbacks(request):
    return render(request, "office/callbacks.html", _callbacks_context())


@require_role("admin")
@require_POST
def callback_create(request):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    form = CallbackCreateForm(request.POST)
    return_to_detail = request.POST.get("next") == "detail"
    if not form.is_valid():
        learner_id = request.POST.get("learner")
        if return_to_detail and learner_id and learner_id.isdigit():
            learner = get_object_or_404(Learner, pk=int(learner_id))
            return render(
                request,
                "office/detail.html",
                _detail_context(request, learner, callback_form=form),
                status=400,
            )
        return render(
            request,
            "office/callbacks.html",
            _callbacks_context(create_form=form),
            status=400,
        )

    learner = form.cleaned_data["learner"]
    try:
        _, created = schedule_callback(
            learner.pk,
            reason=form.cleaned_data["reason"],
            due_date=form.cleaned_data["due_date"],
            request_key=form.cleaned_data["request_key"],
            note=form.cleaned_data["note"],
            actor=request.user,
        )
    except ValidationError as exc:
        form.add_error(None, exc.messages[0])
        if return_to_detail:
            return render(
                request,
                "office/detail.html",
                _detail_context(request, learner, callback_form=form),
                status=400,
            )
        return render(
            request,
            "office/callbacks.html",
            _callbacks_context(create_form=form),
            status=400,
        )

    if created:
        messages.success(request, "Follow-up callback scheduled (manual only).")
    else:
        messages.info(request, "Duplicate callback submission ignored.")

    if return_to_detail:
        return redirect("office:detail", learner_id=learner.pk)
    return redirect("office:callbacks")


@require_role("admin")
@require_POST
def callback_update(request, callback_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    callback = get_object_or_404(Callback, pk=callback_id)
    form = CallbackUpdateForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Invalid callback update.")
        if request.POST.get("next") == "detail":
            return render(
                request,
                "office/detail.html",
                _detail_context(request, callback.learner),
                status=400,
            )
        return render(
            request,
            "office/callbacks.html",
            _callbacks_context(),
            status=400,
        )

    try:
        update_callback_outcome(
            callback.pk,
            outcome=form.cleaned_data["outcome"],
            due_date=form.cleaned_data.get("due_date") if "due_date" in request.POST else None,
            note=form.cleaned_data.get("note") if "note" in request.POST else None,
            actor=request.user,
        )
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        if request.POST.get("next") == "detail":
            return render(
                request,
                "office/detail.html",
                _detail_context(request, callback.learner),
                status=400,
            )
        return render(
            request,
            "office/callbacks.html",
            _callbacks_context(),
            status=400,
        )
    if form.cleaned_data["outcome"] == Callback.Outcome.DECLINED:
        messages.success(
            request, "Callback marked declined and removed from active reminders."
        )
    elif form.cleaned_data["outcome"] == Callback.Outcome.REACHED:
        messages.success(
            request, "Callback marked reached and moved to history."
        )
    else:
        messages.success(request, "Callback status updated.")

    if request.POST.get("next") == "detail":
        return redirect("office:detail", learner_id=callback.learner_id)
    return redirect("office:callbacks")


def _pricing_settings_context(request):
    courses = get_courses()
    fee_settings = get_fee_settings()
    enrolled = credit_accounts().order_by("name", "pk")
    secondary = secondary_credit_accounts().order_by("learner__name", "learner_id", "pk")
    learner_rows = []
    total_available_credits = 0
    total_added_credits = 0
    for learner in enrolled:
        course = courses[learner.course_code]
        available = course["included"] + learner.added_credits - learner.reserved - learner.used
        total_available_credits += available
        total_added_credits += learner.added_credits
        learner_rows.append(
            {
                "learner": learner,
                "enrolment_id": "",
                "course_label": course["label"],
                "included": course["included"],
                "added": learner.added_credits,
                "reserved": learner.reserved,
                "used": learner.used,
                "available": available,
                "can_deduct": learner.added_credits > 0 and available > 0,
            }
        )
    for enr in secondary:
        course = courses[enr.course_code]
        available = course["included"] + enr.added_credits - enr.reserved - enr.used
        total_available_credits += available
        total_added_credits += enr.added_credits
        learner_rows.append(
            {
                "learner": enr.learner,
                "enrolment_id": enr.pk,
                "course_label": f"{course['label']} (added)",
                "included": course["included"],
                "added": enr.added_credits,
                "reserved": enr.reserved,
                "used": enr.used,
                "available": available,
                "can_deduct": enr.added_credits > 0 and available > 0,
            }
        )
    course_rows = []
    for code, info in courses.items():
        included = max(1, int(info["included"]))
        per_credit = info["price_paise"] / included / 100
        custom_extra = info.get("custom_extra_lesson_paise")
        course_rows.append(
            {
                "code": code,
                "label": info["label"],
                "included": info["included"],
                "minutes": info["minutes"],
                "price_rupees": f"{info['price_paise'] / 100:.2f}".rstrip("0").rstrip("."),
                "extra_price_rupees": (
                    f"{custom_extra / 100:.2f}".rstrip("0").rstrip(".")
                    if custom_extra is not None
                    else ""
                ),
                "effective_extra_rupees": f"{info['extra_lesson_paise'] / 100:.2f}".rstrip("0").rstrip("."),
                "per_credit_rupees": f"{per_credit:.0f}" if per_credit.is_integer() else f"{per_credit:.2f}",
                "inclusions": info["inclusions"],
            }
        )
    combo_paise = fee_settings.get("combo_discount_paise", 0)
    return {
        "course_rows": course_rows,
        "extra_lesson_rupees": f"{fee_settings['extra_lesson_paise'] / 100:.2f}".rstrip("0").rstrip("."),
        "combo_discount_rupees": f"{combo_paise / 100:.2f}".rstrip("0").rstrip(".") if combo_paise else "0",
        "free_cancel_hours": fee_settings["free_cancel_hours"],
        "learner_rows": learner_rows,
        "active_course_count": len(course_rows),
        "enrolled_count": len(enrolled),
        "total_available_credits": total_available_credits,
        "total_added_credits": total_added_credits,
    }


@require_role("admin")
@require_http_methods(["GET", "POST"])
def pricing_settings(request):
    from .pricing import reset_pricing_settings, save_course_settings, save_school_fee_settings
    from .validators import parse_rupees_to_paise

    if request.method == "POST":
        if request.POST.get("action") == "reset":
            try:
                reset_pricing_settings()
            except ValidationError as exc:
                messages.error(request, exc.messages[0])
                return redirect("office:settings")
            messages.success(request, "Fee structure and default credits reset to school defaults.")
            return redirect("office:settings")

        try:
            rows = []
            for code in COURSES:
                label = (request.POST.get(f"label_{code}") or "").strip()
                if not label or len(label) > 60:
                    raise ValidationError(f"Enter a short label (1–60 chars) for {code}.")
                try:
                    included = int(request.POST.get(f"included_{code}", ""))
                except (TypeError, ValueError) as exc:
                    raise ValidationError(f"Enter a valid whole number of credits for {label}.") from exc
                if not 1 <= included <= 200:
                    raise ValidationError(f"Credits for {label} must be between 1 and 200.")
                try:
                    minutes = int(request.POST.get(f"minutes_{code}", ""))
                except (TypeError, ValueError) as exc:
                    raise ValidationError(f"Enter valid lesson minutes for {label}.") from exc
                if not 15 <= minutes <= 240:
                    raise ValidationError(f"Lesson duration for {label} must be between 15 and 240 minutes.")
                price_paise = parse_rupees_to_paise(request.POST.get(f"price_{code}", ""))
                raw_extra = (request.POST.get(f"extra_price_{code}") or "").strip()
                course_extra_paise = None
                if code != "refresh" and raw_extra:
                    course_extra_paise = parse_rupees_to_paise(raw_extra)
                inclusions = (request.POST.get(f"inclusions_{code}") or "").strip()[:300]
                rows.append(
                    {
                        "code": code,
                        "label": label,
                        "included": included,
                        "minutes": minutes,
                        "price_paise": price_paise,
                        "extra_lesson_paise": course_extra_paise,
                        "inclusions": inclusions,
                    }
                )

            extra_paise = parse_rupees_to_paise(request.POST.get("extra_lesson_rupees", ""))
            raw_combo = (request.POST.get("combo_discount_rupees") or "").strip()
            combo_paise = 0
            if raw_combo and raw_combo not in ("0", "0.0", "0.00"):
                combo_paise = parse_rupees_to_paise(raw_combo)
            try:
                cancel_hours = int(request.POST.get("free_cancel_hours", ""))
            except (TypeError, ValueError) as exc:
                raise ValidationError("Enter a valid free cancellation window in hours.") from exc
            if not 0 <= cancel_hours <= 48:
                raise ValidationError("Free cancellation window must be between 0 and 48 hours.")

            min_full = min(r["price_paise"] for r in rows if r["code"] in ("two", "car", "plus"))
            with transaction.atomic():
                save_school_fee_settings(
                    extra_paise=extra_paise,
                    combo_discount=combo_paise,
                    free_cancel_hours=cancel_hours,
                    min_full_price=min_full,
                    actor=request.user,
                )
                save_course_settings(rows, actor=request.user, check_discount=combo_paise)
            messages.success(request, "Fee structure and default credits updated.")
            return redirect("office:settings")
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
            return render(
                request,
                "office/settings.html",
                _pricing_settings_context(request),
                status=400,
            )

    return render(request, "office/settings.html", _pricing_settings_context(request))


@require_role("admin")
@require_POST
def credit_adjust(request):
    from .pricing import adjust_learner_credits, set_learner_available_credits

    mode = (request.POST.get("mode") or "delta").strip().lower()
    if mode not in {"set", "delta"}:
        messages.error(request, "Select a valid credit action.")
        return redirect("office:settings")
    reason = (request.POST.get("reason") or "").strip()[:120]
    reason_suffix = f" ({reason})" if reason else ""

    from core.models import CourseEnrolment

    try:
        raw_learner = str(request.POST.get("learner_id", ""))
        enrolment_id = None
        if ":" in raw_learner:
            raw_learner, raw_enr = raw_learner.split(":", 1)
            if raw_enr:
                if not raw_enr.isdecimal() or len(raw_enr) > 18:
                    raise ValueError
                enrolment_id = int(raw_enr)
        elif request.POST.get("enrolment_id"):
            raw_enr = str(request.POST.get("enrolment_id"))
            if not raw_enr.isdecimal() or len(raw_enr) > 18:
                raise ValueError
            enrolment_id = int(raw_enr)
        if not raw_learner.isdecimal() or len(raw_learner) > 18:
            raise ValueError
        learner_id = int(raw_learner)
        if not 0 < learner_id < 2**63:
            raise ValueError
    except (TypeError, ValueError):
        messages.error(request, "Select a valid learner.")
        return redirect("office:settings")

    try:
        if mode == "set":
            try:
                target = int(request.POST.get("target_available", ""))
            except (TypeError, ValueError):
                messages.error(request, "Enter a valid whole number for target available credits.")
                return redirect("office:settings")
            learner, updated, delta = set_learner_available_credits(
                learner_id, target, enrolment_id=enrolment_id, actor=request.user
            )
            if delta == 0:
                messages.info(request, f"{learner.name} already has {updated['available']} available credit(s).")
            else:
                messages.success(
                    request,
                    f"Set {learner.name}'s available credits to {updated['available']} ({delta:+d}){reason_suffix}.",
                )
        else:
            try:
                delta = int(request.POST.get("delta", ""))
            except (TypeError, ValueError):
                messages.error(request, "Enter a valid whole-number credit adjustment.")
                return redirect("office:settings")
            learner, updated = adjust_learner_credits(
                learner_id, delta, enrolment_id=enrolment_id, actor=request.user
            )
            verb = "Added" if delta > 0 else "Deducted"
            messages.success(
                request,
                f"{verb} {abs(delta)} credit(s) for {learner.name}{reason_suffix}. Available credits: {updated['available']}.",
            )
    except (Learner.DoesNotExist, CourseEnrolment.DoesNotExist):
        messages.error(request, "Selected learner or course enrolment was not found.")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect("office:settings")
