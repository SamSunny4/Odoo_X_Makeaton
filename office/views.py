import uuid

from django.contrib import messages
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.db.models import Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.courses import COURSES
from core.models import Learner
from core.roles import require_role, role_of

from .forms import (
    CallbackCreateForm,
    CallbackUpdateForm,
    ExtraChargeForm,
    IntakeUpdateForm,
    LicenceRecordForm,
    OfflineLeadForm,
    PaymentForm,
    PublicEnquiryForm,
    RegistrationForm,
    SearchForm,
    StageActionForm,
)
from .models import Callback, Charge, LicenceRecord, Payment, SchoolRegistration
from .services import (
    active_callback_count,
    add_extra_charge,
    callback_dashboard,
    collections_overview,
    enrol_learner,
    ledger_totals,
    licence_status,
    mark_trial,
    record_payment,
    schedule_callback,
    update_callback_outcome,
    update_intake,
)

PUBLIC_ALLOWED_FIELDS = frozenset(
    {"csrfmiddlewaretoken", "name", "phone", "course_code", "preferred_time"}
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


def _detail_context(
    request,
    learner,
    *,
    intake_form=None,
    licence_form=None,
    payment_form=None,
    extra_form=None,
    callback_form=None,
):
    is_admin = role_of(request.user) == "admin"
    course = COURSES.get(learner.course_code)
    licence = LicenceRecord.objects.filter(learner=learner).first()
    status = licence_status(licence)
    charges = list(Charge.objects.filter(learner=learner))
    payments = list(Payment.objects.filter(learner=learner))
    totals = ledger_totals(learner)
    included = course["included"] if course and learner.stage == Learner.Stage.ENROLLED else 0

    context = {
        "learner": learner,
        "course": course,
        "is_admin": is_admin,
        "licence": licence,
        "licence_status": status,
        "charges": charges,
        "payments": payments,
        "totals": totals,
        "included_lessons": included,
        "entitled_lessons": included + learner.added_credits if learner.stage == Learner.Stage.ENROLLED else 0,
    }
    if is_admin:
        context.update(
            {
                "intake_form": intake_form
                or IntakeUpdateForm(
                    enrolled=(learner.stage == Learner.Stage.ENROLLED),
                    initial={
                        "course_code": learner.course_code,
                        "has_ll": learner.has_ll,
                        "preferred_time": learner.preferred_time,
                        "pickup": learner.pickup,
                        "instructor_preference": learner.instructor_preference,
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
                    initial={
                        "charged_on": timezone.localdate(),
                        "request_key": _new_request_key("ext"),
                    },
                ),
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
    form = RegistrationForm(request.POST if request.method == "POST" else None, initial=initial)
    if form.is_bound:
        if request.FILES or set(request.POST) - {"csrfmiddlewaretoken", *form.fields} or any(
            len(values) != 1 for _, values in request.POST.lists()
        ):
            return HttpResponseBadRequest("Unexpected registration fields.")
        if form.is_valid():
            data = form.cleaned_data
            with transaction.atomic():
                previous = SchoolRegistration.objects.filter(request_key=data["request_key"]).first()
                if previous and request.session.get("setup_registration") == previous.pk:
                    return redirect("office:set_password")
                if (previous or User.objects.filter(username=data["phone"]).exists()
                        or Learner.objects.filter(phone=data["phone"]).filter(
                            Q(user__isnull=False) | Q(registration__isnull=False)
                        ).exists()):
                    form.add_error("phone", "Cannot register this number again. Sign in or contact the office.")
                else:
                    user = User.objects.create_user(username=data["phone"], password=None)
                    user.groups.add(Group.objects.get_or_create(name="learner")[0])
                    learner = Learner.objects.create(
                        user=user,
                        source=Learner.Source.WEB, stage=Learner.Stage.ENQUIRY,
                        has_ll=data["has_ll"] == "yes",
                        **{key: data[key] for key in (
                            "name", "phone", "course_code", "preferred_time",
                            "pickup", "instructor_preference",
                        )},
                    )
                    registration = SchoolRegistration.objects.create(
                        learner=learner, state=data["state"], request_key=data["request_key"]
                    )
                    request.session.cycle_key()
                    request.session["setup_registration"] = registration.pk
                    request.session["setup_expires"] = timezone.now().timestamp() + 1800
                    return redirect("office:set_password")
    return render(request, "office/register.html", {"form": form}, status=400 if form.is_bound else 200)


@sensitive_post_parameters("new_password1", "new_password2")
@never_cache
@require_http_methods(["GET", "POST"])
def set_password(request):
    if request.user.is_authenticated:
        return redirect("home")
    registration_id = request.session.get("setup_registration")
    if not registration_id or timezone.now().timestamp() >= request.session.get("setup_expires", 0):
        request.session.pop("setup_registration", None)
        request.session.pop("setup_expires", None)
        messages.info(request, "Password setup is unavailable. Sign in or contact the office.")
        return redirect("login")
    registration = get_object_or_404(
        SchoolRegistration.objects.select_related("learner__user"), pk=registration_id
    )
    user = registration.learner.user
    if not user or user.has_usable_password() or role_of(user) != "learner":
        return redirect("login")
    form = SetPasswordForm(user, request.POST if request.method == "POST" else None)
    if form.is_bound:
        if request.POST.get("registration_key") != str(registration.request_key):
            return HttpResponseBadRequest("Registration changed. Reload the password page.")
        if form.is_valid():
            with transaction.atomic():
                user.refresh_from_db()
                if user.has_usable_password() or role_of(user) != "learner":
                    return redirect("login")
                form.save()
            request.session.pop("setup_registration", None)
            request.session.pop("setup_expires", None)
            messages.success(request, "Password saved. Sign in with your phone number to track registration.")
            return redirect("login")
    return render(request, "office/set_password.html", {
        "form": form, "registration_key": registration.request_key, "last_four": user.username[-4:],
    })


@require_safe
def landing(request):
    selected = request.GET.get("course")
    initial = {"course_code": selected} if selected in COURSES else {}
    return render(
        request,
        "office/landing.html",
        {"courses": COURSES, "enquiry_form": PublicEnquiryForm(initial=initial)},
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
            {"courses": COURSES, "enquiry_form": form},
            status=400,
        )

    # Always force source=web and stage=enquiry on the server; never echo existing rows.
    Learner.objects.create(
        name=form.cleaned_data["name"],
        phone=form.cleaned_data["phone"],
        course_code=form.cleaned_data["course_code"],
        preferred_time=form.cleaned_data["preferred_time"],
        source=Learner.Source.WEB,
        stage=Learner.Stage.ENQUIRY,
    )
    messages.success(
        request,
        "Enquiry received. Our office will follow up using your fictional contact details.",
    )
    return redirect("office:landing")


def _index_rows(learners):
    learners = learners.select_related("registration")
    licence_map = {
        rec.learner_id: rec
        for rec in LicenceRecord.objects.filter(learner__in=learners)
    }
    today = timezone.localdate()
    return [
        {
            "learner": learner,
            "course_label": COURSES.get(learner.course_code, {}).get(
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
def detail(request, learner_id):
    records = Learner.objects.all()
    if role_of(request.user) == "learner":
        records = records.filter(user=request.user)
    learner = get_object_or_404(records, pk=learner_id)
    return render(request, "office/detail.html", _detail_context(request, learner))


@require_role("admin")
@require_POST
def intake_update(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected
    if "stage" in request.POST or "source" in request.POST:
        return HttpResponseBadRequest("Unexpected fields were rejected.")

    learner = get_object_or_404(Learner, pk=learner_id)
    form = IntakeUpdateForm(request.POST, enrolled=False)
    if not form.is_valid():
        return render(
            request,
            "office/detail.html",
            _detail_context(request, learner, intake_form=form),
            status=400,
        )

    try:
        update_intake(
            learner.pk,
            has_ll=form.cleaned_data["has_ll"],
            preferred_time=form.cleaned_data["preferred_time"],
            pickup=form.cleaned_data["pickup"],
            instructor_preference=form.cleaned_data["instructor_preference"],
            course_code=form.cleaned_data.get("course_code") or None,
        )
    except ValidationError as exc:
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
def licence_update(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner, pk=learner_id)
    instance = LicenceRecord.objects.filter(learner=learner).first()
    form = LicenceRecordForm(request.POST, instance=instance)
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
    messages.success(request, "Document checklist and licence dates updated.")
    return redirect("office:detail", learner_id=learner.pk)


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


@require_role("admin")
@require_POST
def extra_create(request, learner_id):
    rejected = _reject_uploads_or_forbidden(request)
    if rejected is not None:
        return rejected

    learner = get_object_or_404(Learner, pk=learner_id)
    form = ExtraChargeForm(request.POST, course_code=learner.course_code)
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
        messages.success(request, "Add-on charge recorded and 1 lesson credit added.")
    else:
        messages.info(request, "Duplicate add-on submission ignored.")
    return redirect("office:detail", learner_id=learner.pk)


@require_role("admin")
@require_safe
def collections(request):
    context = collections_overview()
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
