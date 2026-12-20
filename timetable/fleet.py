import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core.models import Instructor, Vehicle
from core.forms import student_phone
from core.access import disable, phone_owner_conflict

from .models import InstructorLeave, InstructorProfile, Lesson, ServiceLog, VehicleOutage, VehicleProfile
from .services import SCHOOL_CLOSE, SCHOOL_OPEN, ScheduleError, _local_bounds, vehicle_issue
from .validators import FreeTextError, clean_free_text

DOC_WARNING_DAYS = 30
SERVICE_DUE_SOON_KM = 500
SERVICE_DUE_SOON_DAYS = 14
REPEATED_OUTAGE_THRESHOLD = 2
REPEATED_OUTAGE_DAYS = 30
MIN_INSTRUCTOR_EXPERIENCE_YEARS = 5
MAX_COST_PAISE = 100_000_000  # ₹10,00,000 demo ceiling

CODE_PATTERN = re.compile(r"^[A-Z0-9_-]{2,12}$", re.ASCII)
AMOUNT_PATTERN = re.compile(r"^[0-9]+(?:\.[0-9]{1,2})?$", re.ASCII)


def clean_code(raw_value, *, label="code"):
    code = (raw_value or "").strip().upper()
    if not CODE_PATTERN.match(code):
        raise ScheduleError(f"Use 2–12 letters, digits, hyphens, or underscores for the {label}.")
    return code


def parse_optional_rupees_to_paise(raw_value):
    text = (raw_value or "").strip()
    if not text:
        return 0
    if not AMOUNT_PATTERN.match(text):
        raise ScheduleError("Enter a non-negative amount in rupees with at most 2 decimals.")
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ScheduleError("Enter a valid amount in rupees.") from exc
    paise = int((amount * 100).to_integral_exact())
    if paise > MAX_COST_PAISE:
        raise ScheduleError("Amount exceeds the demo limit.")
    return paise


def _safe_text(value, *, field_name, max_length, required=False):
    try:
        return clean_free_text(
            value, field_name=field_name, max_length=max_length, required=required
        )
    except FreeTextError as exc:
        raise ScheduleError(str(exc)) from exc


def _date_status(valid_until, today, warning_days=DOC_WARNING_DAYS):
    if valid_until is None:
        return "pending", None
    days_left = (valid_until - today).days
    if days_left < 0:
        return "expired", days_left
    if days_left <= warning_days:
        return "expiring_soon", days_left
    return "ok", days_left


def vehicle_compliance(
    vehicle,
    profile,
    *,
    today=None,
    active_outage=None,
    recent_outage_count=0,
):
    today = today or timezone.localdate()
    doc_defs = (
        ("Insurance", getattr(profile, "insurance_valid_until", None)),
        ("PUC", getattr(profile, "puc_valid_until", None)),
        ("Fitness cert.", getattr(profile, "fitness_valid_until", None)),
        ("Road tax", getattr(profile, "road_tax_valid_until", None)),
    )
    doc_checks = []
    warnings = []
    has_alert = False
    has_attention = False

    if active_outage is not None:
        has_alert = True
        warnings.append(
            {
                "code": "out_of_service",
                "level": "alert",
                "message": f"Currently out of service: {active_outage.reason}",
            }
        )

    for label, valid_until in doc_defs:
        status, days_left = _date_status(valid_until, today)
        doc_checks.append(
            {
                "label": label,
                "valid_until": valid_until,
                "status": status,
                "days_left": days_left,
            }
        )
        if status == "expired":
            has_alert = True
            warnings.append(
                {
                    "code": "doc_expired",
                    "level": "alert",
                    "message": f"{label} expired on {valid_until:%d %b %Y}.",
                }
            )
        elif status == "expiring_soon":
            has_attention = True
            warnings.append(
                {
                    "code": "doc_expiring",
                    "level": "warning",
                    "message": (
                        f"{label} expires in {days_left} day"
                        f"{'s' if days_left != 1 else ''} ({valid_until:%d %b %Y})."
                    ),
                }
            )
        elif status == "pending":
            has_attention = True

    cmvr_checks = []
    if vehicle.kind == Vehicle.Kind.CAR:
        cmvr_checks.append(
            ("Dual-control pedals", bool(getattr(profile, "dual_control_fitted", False)))
        )
    cmvr_checks.extend(
        [
            ("Red 'L' plates (front & rear)", bool(getattr(profile, "l_plate_displayed", False))),
            ("School name/address/phone", bool(getattr(profile, "branding_displayed", False))),
            ("RC verified (checkbox only)", bool(getattr(profile, "rc_verified", False))),
        ]
    )
    missing_cmvr = [label for label, ok in cmvr_checks if not ok]
    if missing_cmvr:
        has_attention = True
        warnings.append(
            {
                "code": "cmvr_pending",
                "level": "warning",
                "message": f"CMVR Rule 24 checklist pending: {', '.join(missing_cmvr)}.",
            }
        )

    odometer = getattr(profile, "odometer_km", 0) or 0
    last_service = getattr(profile, "last_service_km", 0) or 0
    interval = getattr(profile, "service_interval_km", 5000) or 5000
    next_service_due = getattr(profile, "next_service_due", None)

    km_since_service = max(0, odometer - last_service)
    km_to_service = interval - km_since_service
    service_status = "ok"
    if profile is None:
        service_status = "pending"
    elif km_to_service <= 0:
        service_status = "overdue"
        has_alert = True
        warnings.append(
            {
                "code": "service_overdue_km",
                "level": "alert",
                "message": f"Periodic service overdue by {-km_to_service:,} km.",
            }
        )
    elif km_to_service <= SERVICE_DUE_SOON_KM:
        service_status = "due_soon"
        has_attention = True
        warnings.append(
            {
                "code": "service_due_soon_km",
                "level": "warning",
                "message": f"Periodic service due in {km_to_service:,} km.",
            }
        )

    if next_service_due is not None:
        due_status, days_left = _date_status(
            next_service_due, today, warning_days=SERVICE_DUE_SOON_DAYS
        )
        if due_status == "expired":
            service_status = "overdue"
            has_alert = True
            warnings.append(
                {
                    "code": "service_overdue_date",
                    "level": "alert",
                    "message": f"Scheduled service date passed ({next_service_due:%d %b %Y}).",
                }
            )
        elif due_status == "expiring_soon":
            if service_status != "overdue":
                service_status = "due_soon"
            has_attention = True
            warnings.append(
                {
                    "code": "service_due_soon_date",
                    "level": "warning",
                    "message": (
                        f"Scheduled service due in {days_left} day"
                        f"{'s' if days_left != 1 else ''} ({next_service_due:%d %b %Y})."
                    ),
                }
            )

    if recent_outage_count >= REPEATED_OUTAGE_THRESHOLD:
        has_attention = True
        warnings.append(
            {
                "code": "repeated_breakdowns",
                "level": "warning",
                "message": (
                    f"{recent_outage_count} outages logged in the past "
                    f"{REPEATED_OUTAGE_DAYS} days — inspect mechanical health."
                ),
            }
        )

    if profile is not None and not profile.active:
        readiness = "inactive"
    elif has_alert:
        readiness = "alert"
    elif has_attention:
        readiness = "attention"
    else:
        readiness = "ready"

    return {
        "doc_checks": doc_checks,
        "cmvr_checks": cmvr_checks,
        "km_since_service": km_since_service,
        "km_to_service": km_to_service,
        "service_status": service_status,
        "recent_outage_count": recent_outage_count,
        "warnings": warnings,
        "readiness": readiness,
        "has_alert": has_alert,
        "has_attention": has_attention,
    }


def instructor_compliance(instructor, profile, *, today=None, on_leave_today=False):
    today = today or timezone.localdate()
    warnings = []
    has_alert = False
    has_attention = False

    exp = getattr(profile, "experience_years", 0) or 0
    if profile is not None and exp < MIN_INSTRUCTOR_EXPERIENCE_YEARS:
        has_attention = True
        warnings.append(
            {
                "code": "low_experience",
                "level": "warning",
                "message": (
                    f"CMVR Rule 24 specifies {MIN_INSTRUCTOR_EXPERIENCE_YEARS}+ years "
                    f"driving experience (recorded: {exp})."
                ),
            }
        )

    lic_date = getattr(profile, "instructor_licence_valid_until", None)
    licence_status, days_left = _date_status(lic_date, today)
    if licence_status == "expired":
        has_alert = True
        warnings.append(
            {
                "code": "licence_expired",
                "level": "alert",
                "message": f"Instructor licence expired on {lic_date:%d %b %Y}.",
            }
        )
    elif licence_status == "expiring_soon":
        has_attention = True
        warnings.append(
            {
                "code": "licence_expiring",
                "level": "warning",
                "message": (
                    f"Instructor licence expires in {days_left} day"
                    f"{'s' if days_left != 1 else ''} ({lic_date:%d %b %Y})."
                ),
            }
        )

    cmvr_checks = [
        ("5+ yrs driving experience", exp >= MIN_INSTRUCTOR_EXPERIENCE_YEARS),
        ("10th pass certificate seen", bool(getattr(profile, "qualification_10th_seen", False))),
        ("Motor mechanic cert. seen", bool(getattr(profile, "mechanic_cert_seen", False))),
        ("Instructor licence seen (checkbox)", bool(getattr(profile, "instructor_licence_seen", False))),
        ("Traffic rules & signs assessed", bool(getattr(profile, "traffic_rules_assessed", False))),
    ]
    missing = [label for label, ok in cmvr_checks if not ok]
    if missing:
        has_attention = True
        warnings.append(
            {
                "code": "cmvr_pending",
                "level": "warning",
                "message": f"CMVR checklist pending: {', '.join(missing)}.",
            }
        )

    if profile is not None and not profile.active:
        readiness = "inactive"
    elif on_leave_today:
        readiness = "on_leave"
    elif has_alert:
        readiness = "alert"
    elif has_attention:
        readiness = "attention"
    else:
        readiness = "ready"

    return {
        "licence_status": licence_status,
        "days_left": days_left,
        "cmvr_checks": cmvr_checks,
        "warnings": warnings,
        "readiness": readiness,
        "has_alert": has_alert,
        "has_attention": has_attention,
    }


def _today_vehicle_minutes(today):
    day_start, day_end = _local_bounds(today)
    totals = {}
    lessons = Lesson.objects.filter(
        start__gte=day_start,
        start__lt=day_end,
        status__in=(Lesson.Status.BOOKED, Lesson.Status.COMPLETED),
    ).values_list("vehicle_id", "start", "end")
    for vehicle_id, start, end in lessons:
        minutes = int((end - start).total_seconds() // 60)
        totals[vehicle_id] = totals.get(vehicle_id, 0) + minutes
    return totals


def _today_instructor_stats(today):
    day_start, day_end = _local_bounds(today)
    stats = {}
    lessons = Lesson.objects.filter(
        start__gte=day_start,
        start__lt=day_end,
        status__in=(Lesson.Status.BOOKED, Lesson.Status.COMPLETED),
    ).values_list("instructor_id", "start", "end")
    for instructor_id, start, end in lessons:
        entry = stats.setdefault(instructor_id, {"count": 0, "minutes": 0})
        entry["count"] += 1
        entry["minutes"] += int((end - start).total_seconds() // 60)
    return stats


def fleet_overview(*, kind_filter="all", today=None, now=None):
    today = today or timezone.localdate()
    now = now or timezone.now()
    all_vehicles = list(Vehicle.objects.select_related("profile").order_by("kind", "code"))
    active_outages = {}
    for outage in (
        VehicleOutage.objects.filter(starts_at__lte=now)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
        .order_by("starts_at", "pk")
    ):
        active_outages.setdefault(outage.vehicle_id, outage)

    since = now - timedelta(days=REPEATED_OUTAGE_DAYS)
    recent_counts = {}
    for vehicle_id in VehicleOutage.objects.filter(starts_at__gte=since).values_list(
        "vehicle_id", flat=True
    ):
        recent_counts[vehicle_id] = recent_counts.get(vehicle_id, 0) + 1

    day_minutes = _today_vehicle_minutes(today)
    rows = []
    stats = {
        "total": len(all_vehicles),
        "cars": sum(1 for v in all_vehicles if v.kind == Vehicle.Kind.CAR),
        "scooters": sum(1 for v in all_vehicles if v.kind == Vehicle.Kind.SCOOTER),
        "out_of_service": 0,
        "doc_alerts": 0,
        "service_alerts": 0,
    }

    for vehicle in all_vehicles:
        profile = getattr(vehicle, "profile", None)
        outage = active_outages.get(vehicle.pk)
        comp = vehicle_compliance(
            vehicle,
            profile,
            today=today,
            active_outage=outage,
            recent_outage_count=recent_counts.get(vehicle.pk, 0),
        )
        if outage is not None:
            stats["out_of_service"] += 1
        if any(w["code"] in ("doc_expired", "doc_expiring") for w in comp["warnings"]):
            stats["doc_alerts"] += 1
        if comp["service_status"] in ("overdue", "due_soon"):
            stats["service_alerts"] += 1

        if kind_filter in (Vehicle.Kind.CAR, Vehicle.Kind.SCOOTER) and vehicle.kind != kind_filter:
            continue
        rows.append(
            {
                "vehicle": vehicle,
                "profile": profile,
                "active_outage": outage,
                "compliance": comp,
                "today_minutes": day_minutes.get(vehicle.pk, 0),
            }
        )

    return {
        "all_vehicles": all_vehicles,
        "rows": rows,
        "stats": stats,
        "kind_filter": kind_filter,
        "today": today,
    }


def _onboarding_state(instructor, profile, now=None):
    now = now or timezone.now()
    if profile is not None and not profile.active:
        return "disabled", "Disabled"
    if profile and profile.onboarding_error:
        if not student_phone(profile.phone):
            return "missing_phone", "Missing phone"
        return "verification_unavailable", "Verification blocked"
    if not instructor.user_id:
        if not profile or not student_phone(profile.phone):
            return "missing_phone", "Missing phone"
        return "no_login", "Ready to invite"
    user = instructor.user
    if user.is_active and user.has_usable_password():
        return "active", "Active"
    access = getattr(user, "access", None)
    if access and access.last_error:
        return "verification_unavailable", "Verification blocked"
    if access and access.expires:
        if access.expires <= now:
            return "invite_expired", "Invite expired"
        if access.delivered_at:
            return "invite_delivered", "Delivered · awaiting activation"
        return "invite_issued", "Issued · awaiting delivery"
    return "activation_pending", "Activation pending"


def instructors_overview(*, shift_filter="all", onboarding_filter="all", today=None):
    today = today or timezone.localdate()
    now = timezone.now()
    all_instructors = list(
        Instructor.objects.select_related("profile", "user", "user__access").order_by("code")
    )
    leave_ids = set(
        InstructorLeave.objects.filter(date=today).values_list("instructor_id", flat=True)
    )
    day_stats = _today_instructor_stats(today)

    rows = []
    stats = {
        "total": len(all_instructors),
        "on_leave": 0,
        "alerts": 0,
        "morning": 0,
        "evening": 0,
        "needs_onboarding": 0,
    }

    for instructor in all_instructors:
        profile = getattr(instructor, "profile", None)
        on_leave = instructor.pk in leave_ids
        comp = instructor_compliance(
            instructor, profile, today=today, on_leave_today=on_leave
        )
        onboarding_code, onboarding_label = _onboarding_state(instructor, profile, now)
        needs_setup = onboarding_code not in ("active", "disabled")
        if needs_setup:
            stats["needs_onboarding"] += 1
        if on_leave:
            stats["on_leave"] += 1
        if comp["has_alert"] or comp["has_attention"]:
            stats["alerts"] += 1
        if instructor.shift_start.hour < 12:
            stats["morning"] += 1
            shift_group = "morning"
        else:
            stats["evening"] += 1
            shift_group = "evening"

        if shift_filter in ("morning", "evening") and shift_group != shift_filter:
            continue
        if onboarding_filter == "needs_setup" and not needs_setup:
            continue
        entry = day_stats.get(instructor.pk, {"count": 0, "minutes": 0})
        access = getattr(getattr(instructor, "user", None), "access", None)
        onboarding_error = (
            (profile.onboarding_error if profile else "")
            or (access.last_error if access else "")
        )
        rows.append(
            {
                "instructor": instructor,
                "profile": profile,
                "on_leave_today": on_leave,
                "compliance": comp,
                "onboarding_code": onboarding_code,
                "onboarding_label": onboarding_label,
                "onboarding_error": onboarding_error,
                "needs_setup": needs_setup,
                "today_lessons": entry["count"],
                "today_minutes": entry["minutes"],
            }
        )

    return {
        "all_instructors": all_instructors,
        "rows": rows,
        "stats": stats,
        "shift_filter": shift_filter,
        "onboarding_filter": onboarding_filter,
        "today": today,
    }


def create_vehicle_with_profile(*, code, kind, make_model="", transmission=None, fuel_type=None, model_year=None, odometer_km=0, actor=None):
    clean = clean_code(code, label="vehicle code")
    if kind not in (Vehicle.Kind.CAR, Vehicle.Kind.SCOOTER):
        raise ScheduleError("Choose car or scooter.")
    clean_model = _safe_text(make_model, field_name="make/model", max_length=80)
    default_transmission = (
        VehicleProfile.Transmission.GEARLESS
        if kind == Vehicle.Kind.SCOOTER
        else VehicleProfile.Transmission.MANUAL
    )
    default_interval = 3000 if kind == Vehicle.Kind.SCOOTER else 5000
    try:
        with transaction.atomic():
            vehicle = Vehicle.objects.create(code=clean, kind=kind)
            profile = VehicleProfile.objects.create(
                vehicle=vehicle,
                make_model=clean_model,
                transmission=transmission or default_transmission,
                fuel_type=fuel_type or VehicleProfile.FuelType.PETROL,
                model_year=model_year,
                odometer_km=odometer_km or 0,
                last_service_km=odometer_km or 0,
                service_interval_km=default_interval,
                updated_by=actor,
            )
    except IntegrityError as exc:
        raise ScheduleError(f"Vehicle code {clean} already exists.") from exc
    return vehicle, profile


def update_vehicle_profile(*, vehicle_id, data, actor=None):
    with transaction.atomic():
        vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
        profile, _ = VehicleProfile.objects.get_or_create(
            vehicle=vehicle,
            defaults={
                "transmission": (
                    VehicleProfile.Transmission.GEARLESS
                    if vehicle.kind == Vehicle.Kind.SCOOTER
                    else VehicleProfile.Transmission.MANUAL
                ),
                "service_interval_km": 3000 if vehicle.kind == Vehicle.Kind.SCOOTER else 5000,
            },
        )
        profile.make_model = _safe_text(
            data.get("make_model"), field_name="make/model", max_length=80
        )
        profile.transmission = data["transmission"]
        profile.fuel_type = data["fuel_type"]
        profile.model_year = data.get("model_year")
        profile.colour = _safe_text(
            data.get("colour"), field_name="colour", max_length=30
        )
        profile.active = bool(data.get("active"))
        profile.dual_control_fitted = (
            bool(data.get("dual_control_fitted"))
            if vehicle.kind == Vehicle.Kind.CAR
            else False
        )
        profile.l_plate_displayed = bool(data.get("l_plate_displayed"))
        profile.branding_displayed = bool(data.get("branding_displayed"))
        profile.rc_verified = bool(data.get("rc_verified"))
        profile.insurance_provider = _safe_text(
            data.get("insurance_provider"),
            field_name="insurance provider",
            max_length=80,
        )
        profile.insurance_valid_until = data.get("insurance_valid_until")
        profile.puc_valid_until = data.get("puc_valid_until")
        profile.fitness_valid_until = data.get("fitness_valid_until")
        profile.road_tax_valid_until = data.get("road_tax_valid_until")
        odometer = data.get("odometer_km") or 0
        last_service = data.get("last_service_km") or 0
        if last_service > odometer:
            raise ScheduleError("Last service odometer cannot exceed current odometer reading.")
        if not data.get("confirm_odometer_reset") and odometer < profile.odometer_km:
            from django.db.models import Max
            from academy.models import Fuel
            from .models import TestChecklist
            recorded_max = max(
                ServiceLog.objects.filter(vehicle=vehicle).aggregate(m=Max("odometer_km"))["m"] or 0,
                Fuel.objects.filter(vehicle=vehicle).aggregate(m=Max("odometer"))["m"] or 0,
                TestChecklist.objects.filter(vehicle=vehicle).aggregate(m=Max("odometer_after_km"))["m"] or 0,
            )
            if odometer < recorded_max:
                raise ScheduleError(
                    f"Odometer ({odometer:,} km) is lower than recorded history ({recorded_max:,} km). "
                    "Tick 'Confirm odometer correction' to override."
                )
        profile.odometer_km = odometer
        profile.last_service_km = last_service
        profile.service_interval_km = data["service_interval_km"]
        profile.next_service_due = data.get("next_service_due")
        profile.avg_kmpl = data.get("avg_kmpl")
        profile.daily_cost_paise = data.get("daily_cost_paise", 0)
        profile.notes = _safe_text(data.get("notes"), field_name="notes", max_length=200)
        profile.updated_by = actor
        profile.save()
        return vehicle, profile


def record_service_log(
    *,
    vehicle_id,
    service_date,
    odometer_km,
    kind,
    cost_paise,
    summary,
    next_service_due=None,
    actor=None,
):
    clean_summary = _safe_text(
        summary, field_name="service summary", max_length=200, required=True
    )
    with transaction.atomic():
        vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
        profile, _ = VehicleProfile.objects.get_or_create(vehicle=vehicle)
        log = ServiceLog.objects.create(
            vehicle=vehicle,
            service_date=service_date,
            odometer_km=odometer_km,
            kind=kind,
            cost_paise=cost_paise,
            summary=clean_summary,
            recorded_by=actor,
        )
        update_fields = []
        if odometer_km > profile.odometer_km:
            profile.odometer_km = odometer_km
            update_fields.append("odometer_km")
        if kind in (ServiceLog.Kind.PERIODIC, ServiceLog.Kind.FITNESS_PREP):
            if odometer_km >= profile.last_service_km:
                profile.last_service_km = odometer_km
                update_fields.append("last_service_km")
            if next_service_due is not None:
                profile.next_service_due = next_service_due
                update_fields.append("next_service_due")
            elif profile.next_service_due is not None and profile.next_service_due <= service_date:
                profile.next_service_due = None
                update_fields.append("next_service_due")
        if update_fields:
            profile.updated_by = actor
            update_fields.extend(["updated_by", "updated_at"])
            profile.save(update_fields=update_fields)
        return log


def instructor_phone(raw, instructor=None):
    phone = student_phone(raw or "")
    if not phone:
        if raw:
            raise ScheduleError("Use a 10-digit mobile number for instructor access.")
        return ""
    conflict = phone_owner_conflict(
        phone,
        exclude_instructor_id=instructor.pk if instructor else None,
        exclude_user_id=instructor.user_id if instructor else None,
    )
    if conflict:
        raise ScheduleError(conflict)
    return phone


def create_instructor_with_profile(
    *,
    code,
    name,
    shift_start,
    shift_end,
    phone="",
    experience_years=0,
    teaches_car=True,
    teaches_scooter=False,
    actor=None,
):
    clean = clean_code(code, label="instructor code")
    clean_name = _safe_text(name, field_name="instructor name", max_length=100, required=True)
    if shift_start < SCHOOL_OPEN or shift_end > SCHOOL_CLOSE or shift_end <= shift_start:
        raise ScheduleError("Shift must fit inside school hours (06:00–20:00) with end after start.")
    try:
        with transaction.atomic():
            clean_phone = instructor_phone(phone)
            instructor = Instructor.objects.create(
                code=clean,
                name=clean_name,
                shift_start=shift_start,
                shift_end=shift_end,
            )
            profile = InstructorProfile.objects.create(
                instructor=instructor,
                phone=clean_phone,
                experience_years=experience_years or 0,
                teaches_car=bool(teaches_car),
                teaches_scooter=bool(teaches_scooter),
                updated_by=actor,
            )
    except IntegrityError as exc:
        if "phone" in str(exc).lower():
            raise ScheduleError("This number is already assigned to another instructor.") from exc
        raise ScheduleError(f"Instructor code {clean} already exists.") from exc
    return instructor, profile


def update_instructor_and_profile(*, instructor_id, data, now=None, actor=None):
    now = now or timezone.now()
    shift_start = data["shift_start"]
    shift_end = data["shift_end"]
    if shift_start < SCHOOL_OPEN or shift_end > SCHOOL_CLOSE or shift_end <= shift_start:
        raise ScheduleError("Shift must fit inside school hours (06:00–20:00) with end after start.")

    with transaction.atomic():
        instructor = Instructor.objects.select_for_update().get(pk=instructor_id)
        if shift_start != instructor.shift_start or shift_end != instructor.shift_end:
            upcoming = Lesson.objects.filter(
                instructor=instructor,
                status__in=(Lesson.Status.BOOKED, Lesson.Status.NEEDS_RESCHEDULE),
                end__gt=now,
            ).select_related("learner")
            for lesson in upcoming:
                pickup_start = timezone.localtime(
                    lesson.start - timedelta(minutes=lesson.learner.pickup_minutes)
                ).time()
                l_end = timezone.localtime(lesson.end).time()
                if pickup_start < shift_start or l_end > shift_end:
                    raise ScheduleError(
                        "Cannot shrink shift while an upcoming lesson or its pickup sits outside the new hours."
                    )

        instructor.name = _safe_text(
            data["name"], field_name="instructor name", max_length=100, required=True
        )
        instructor.shift_start = shift_start
        instructor.shift_end = shift_end
        instructor.save(update_fields=["name", "shift_start", "shift_end"])

        profile, _ = InstructorProfile.objects.get_or_create(instructor=instructor)
        phone = instructor_phone(data.get("phone"), instructor)
        if not data.get("active") or student_phone(profile.phone) != (phone or None):
            disable(instructor)
        profile.phone = phone
        profile.woman_instructor = bool(data.get("woman_instructor"))
        profile.hourly_paise = int((data.get("hourly_rate") or 0) * 100)
        profile.teaches_car = bool(data.get("teaches_car"))
        profile.teaches_scooter = bool(data.get("teaches_scooter"))
        profile.languages = _safe_text(
            data.get("languages"), field_name="languages", max_length=80
        )
        profile.active = bool(data.get("active"))
        profile.experience_years = data.get("experience_years") or 0
        profile.qualification_10th_seen = bool(data.get("qualification_10th_seen"))
        profile.mechanic_cert_seen = bool(data.get("mechanic_cert_seen"))
        profile.instructor_licence_seen = bool(data.get("instructor_licence_seen"))
        profile.instructor_licence_valid_until = data.get("instructor_licence_valid_until")
        profile.traffic_rules_assessed = bool(data.get("traffic_rules_assessed"))
        profile.notes = _safe_text(data.get("notes"), field_name="notes", max_length=200)
        profile.updated_by = actor
        try:
            with transaction.atomic():
                profile.save()
        except IntegrityError as exc:
            raise ScheduleError("This number is already assigned to another instructor.") from exc
        return instructor, profile


def _normalize(value, low, high, *, invert=False):
    if value is None or high <= low:
        return 0.0
    ratio = (float(value) - float(low)) / (float(high) - float(low))
    ratio = max(0.0, min(1.0, ratio))
    return (1.0 - ratio) if invert else ratio


def rank_vehicles_for_equalisation(candidates, *, today=None):
    """Rank candidate dicts [{vehicle, profile, minutes, recent_outages}] by balanced score.

    Lower score = preferred next assignment. When no profile metrics exist, ordering
    falls back cleanly to (minutes_today, vehicle.code).
    """
    today = today or timezone.localdate()
    costs = [
        item["profile"].daily_cost_paise
        for item in candidates
        if item.get("profile") and (item["profile"].daily_cost_paise or 0) > 0
    ]
    kmpls = [
        float(item["profile"].avg_kmpl)
        for item in candidates
        if item.get("profile") and item["profile"].avg_kmpl is not None
    ]
    odos = [
        item["profile"].odometer_km
        for item in candidates
        if item.get("profile") and (item["profile"].odometer_km or 0) > 0
    ]
    has_any_metrics = bool(costs or kmpls or odos)

    cost_low, cost_high = (min(costs), max(costs)) if costs else (0, 0)
    kmpl_low, kmpl_high = (min(kmpls), max(kmpls)) if kmpls else (0.0, 0.0)
    odo_low, odo_high = (min(odos), max(odos)) if odos else (0, 0)

    ranked = []
    for item in candidates:
        vehicle = item["vehicle"]
        profile = item.get("profile")
        minutes = int(item.get("minutes", 0))
        recent_outages = int(item.get("recent_outages", 0))

        load_pts = float(minutes)
        cost_pts = (
            round(_normalize(profile.daily_cost_paise, cost_low, cost_high) * 20.0, 1)
            if (profile and (profile.daily_cost_paise or 0) > 0 and costs)
            else 0.0
        )
        fuel_pts = (
            round(
                _normalize(float(profile.avg_kmpl), kmpl_low, kmpl_high, invert=True)
                * 15.0,
                1,
            )
            if (profile and profile.avg_kmpl is not None and kmpls)
            else 0.0
        )
        odometer_pts = (
            round(_normalize(profile.odometer_km, odo_low, odo_high) * 15.0, 1)
            if (profile and (profile.odometer_km or 0) > 0 and odos)
            else 0.0
        )

        service_pts = 0.0
        compliance_pts = 0.0
        service_status = "pending"
        expired_docs = False
        if profile is not None:
            comp = vehicle_compliance(
                vehicle,
                profile,
                today=today,
                recent_outage_count=recent_outages,
            )
            service_status = comp["service_status"]
            if service_status == "overdue":
                service_pts = 25.0
            elif service_status == "due_soon":
                service_pts = 10.0
            expired_docs = any(
                doc["status"] == "expired" for doc in comp["doc_checks"]
            )
            if expired_docs:
                compliance_pts = 20.0
        if recent_outages > 0:
            has_any_metrics = True
        outage_pts = float(recent_outages * 15)

        score = round(
            load_pts
            + cost_pts
            + fuel_pts
            + odometer_pts
            + service_pts
            + outage_pts
            + compliance_pts,
            1,
        )
        ranked.append(
            {
                "vehicle": vehicle,
                "profile": profile,
                "minutes": minutes,
                "recent_outages": recent_outages,
                "service_status": service_status,
                "expired_docs": expired_docs,
                "score": score,
                "breakdown": {
                    "load": load_pts,
                    "cost": cost_pts,
                    "fuel": fuel_pts,
                    "odometer": odometer_pts,
                    "service": service_pts,
                    "outages": outage_pts,
                    "compliance": compliance_pts,
                },
            }
        )

    ranked.sort(key=lambda entry: (entry["score"], entry["minutes"], entry["vehicle"].code))
    max_score = max((entry["score"] for entry in ranked), default=0.0)
    for index, entry in enumerate(ranked):
        entry["rank"] = index + 1
        entry["bar_pct"] = (
            int(round((entry["score"] / max_score) * 100)) if max_score > 0 else 8
        )
        if not has_any_metrics:
            if index == 0:
                entry["reason"] = (
                    f"Fewest teaching minutes today ({entry['minutes']} min); "
                    "vehicle code breaks ties."
                )
            else:
                entry["reason"] = f"{entry['minutes']} min booked today."
        else:
            parts = [f"{entry['minutes']} min today"]
            profile = entry["profile"]
            if profile is not None:
                if profile.daily_cost_paise:
                    whole, frac = divmod(profile.daily_cost_paise, 100)
                    parts.append(
                        f"₹{whole:,}.{frac:02d}/day" if frac else f"₹{whole:,}/day"
                    )
                if profile.avg_kmpl is not None:
                    parts.append(f"{profile.avg_kmpl} km/L")
                if profile.odometer_km:
                    parts.append(f"{profile.odometer_km:,} km")
            if entry["service_status"] in ("overdue", "due_soon"):
                parts.append(f"service {entry['service_status'].replace('_', ' ')}")
            if entry["recent_outages"]:
                parts.append(f"{entry['recent_outages']} outage(s)/30d")
            if entry["expired_docs"]:
                parts.append("expired doc")
            prefix = "Best equalisation score" if index == 0 else "Score"
            entry["reason"] = f"{prefix} ({entry['score']:.1f}): " + ", ".join(parts) + "."
    return ranked


def equalisation_overview(*, kind_filter="car", today=None, now=None):
    today = today or timezone.localdate()
    now = now or timezone.now()
    if kind_filter not in ("car", "scooter", "all"):
        kind_filter = "car"

    vehicles_qs = Vehicle.objects.select_related("profile").order_by("kind", "code")
    if kind_filter in (Vehicle.Kind.CAR, Vehicle.Kind.SCOOTER):
        vehicles_qs = vehicles_qs.filter(kind=kind_filter)
    vehicles = list(vehicles_qs)

    active_outage_ids = set(
        VehicleOutage.objects.filter(starts_at__lte=now)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
        .values_list("vehicle_id", flat=True)
    )
    since = now - timedelta(days=REPEATED_OUTAGE_DAYS)
    recent_counts = {}
    for vehicle_id in VehicleOutage.objects.filter(starts_at__gte=since).values_list(
        "vehicle_id", flat=True
    ):
        recent_counts[vehicle_id] = recent_counts.get(vehicle_id, 0) + 1
    day_minutes = _today_vehicle_minutes(today)

    eligible = []
    excluded = []
    for vehicle in vehicles:
        profile = getattr(vehicle, "profile", None)
        if profile is not None and not profile.active:
            excluded.append({"vehicle": vehicle, "reason": "Inactive"})
            continue
        if vehicle.pk in active_outage_ids:
            excluded.append({"vehicle": vehicle, "reason": "Active outage"})
            continue
        issue = vehicle_issue(vehicle, today)
        if issue:
            excluded.append({"vehicle": vehicle, "reason": issue})
            continue
        eligible.append(
            {
                "vehicle": vehicle,
                "profile": profile,
                "minutes": day_minutes.get(vehicle.pk, 0),
                "recent_outages": recent_counts.get(vehicle.pk, 0),
            }
        )

    ranked = rank_vehicles_for_equalisation(eligible, today=today)
    kmpls = [
        float(r["profile"].avg_kmpl)
        for r in ranked
        if r["profile"] and r["profile"].avg_kmpl is not None
    ]
    costs = [
        r["profile"].daily_cost_paise
        for r in ranked
        if r["profile"] and (r["profile"].daily_cost_paise or 0) > 0
    ]
    stats = {
        "eligible_count": len(ranked),
        "excluded_count": len(excluded),
        "top_vehicle": ranked[0]["vehicle"].code if ranked else "—",
        "avg_kmpl": round(sum(kmpls) / len(kmpls), 1) if kmpls else None,
        "avg_daily_cost_paise": int(round(sum(costs) / len(costs))) if costs else 0,
    }
    return {
        "ranked": ranked,
        "excluded": excluded,
        "stats": stats,
        "kind_filter": kind_filter,
        "today": today,
    }


def fleet_economics(*, days=30, today=None):
    today = today or timezone.localdate()
    cutoff = today - timedelta(days=days - 1) if days is not None else None

    vehicles = list(Vehicle.objects.select_related("profile").order_by("kind", "code"))
    all_logs = list(ServiceLog.objects.filter(service_date__lte=today))
    maint_total_by_v = {}
    maint_window_by_v = {}
    maintenance_total_paise = 0
    maintenance_window_paise = 0
    for log in all_logs:
        maintenance_total_paise += log.cost_paise
        maint_total_by_v[log.vehicle_id] = (
            maint_total_by_v.get(log.vehicle_id, 0) + log.cost_paise
        )
        if cutoff is None or log.service_date >= cutoff:
            maintenance_window_paise += log.cost_paise
            maint_window_by_v[log.vehicle_id] = (
                maint_window_by_v.get(log.vehicle_id, 0) + log.cost_paise
            )

    from academy.models import Fine, Fuel
    all_fuel = list(Fuel.objects.filter(day__lte=today))
    fuel_total_paise = 0
    fuel_window_paise = 0
    fuel_window_by_v = {}
    for entry in all_fuel:
        fuel_total_paise += entry.paise
        if cutoff is None or entry.day >= cutoff:
            fuel_window_paise += entry.paise
            fuel_window_by_v[entry.vehicle_id] = fuel_window_by_v.get(entry.vehicle_id, 0) + entry.paise

    all_fines = list(Fine.objects.filter(occurred__date__lte=today))
    fine_total_paise = 0
    fine_window_paise = 0
    fine_window_by_v = {}
    for entry in all_fines:
        fine_total_paise += entry.paise
        if cutoff is None or timezone.localtime(entry.occurred).date() >= cutoff:
            fine_window_paise += entry.paise
            fine_window_by_v[entry.vehicle_id] = fine_window_by_v.get(entry.vehicle_id, 0) + entry.paise

    lessons_qs = Lesson.objects.filter(status=Lesson.Status.COMPLETED, start__date__lte=today).exclude(purpose="test")
    minutes_window_by_v = {}
    minutes_total_by_v = {}
    for vehicle_id, start, end in lessons_qs.values_list("vehicle_id", "start", "end"):
        mins = int((end - start).total_seconds() // 60)
        minutes_total_by_v[vehicle_id] = minutes_total_by_v.get(vehicle_id, 0) + mins
        if cutoff is None or timezone.localtime(start).date() >= cutoff:
            minutes_window_by_v[vehicle_id] = (
                minutes_window_by_v.get(vehicle_id, 0) + mins
            )

    daily_operating_total_paise = 0
    rows = []
    for vehicle in vehicles:
        profile = getattr(vehicle, "profile", None)
        is_active = profile.active if profile is not None else True
        daily_cost = (profile.daily_cost_paise if profile else 0) or 0
        if is_active:
            daily_operating_total_paise += daily_cost
        maint_w = maint_window_by_v.get(vehicle.pk, 0)
        maint_t = maint_total_by_v.get(vehicle.pk, 0)
        fuel_w = fuel_window_by_v.get(vehicle.pk, 0)
        fine_w = fine_window_by_v.get(vehicle.pk, 0)
        mins_w = minutes_window_by_v.get(vehicle.pk, 0)
        est_op_w = daily_cost * days if (days is not None and is_active) else 0
        total_cost_w = maint_w + est_op_w
        cost_per_hour = (
            int(round((total_cost_w * 60) / mins_w)) if mins_w > 0 else None
        )
        rows.append(
            {
                "vehicle": vehicle,
                "profile": profile,
                "active": is_active,
                "daily_cost_paise": daily_cost,
                "maintenance_window_paise": maint_w,
                "maintenance_total_paise": maint_t,
                "fuel_window_paise": fuel_w,
                "fine_window_paise": fine_w,
                "est_operating_window_paise": est_op_w,
                "minutes_window": mins_w,
                "hours_window": round(mins_w / 60, 1),
                "cost_per_hour_paise": cost_per_hour,
            }
        )

    window_operating_paise = (
        daily_operating_total_paise * days if days is not None else 0
    )
    total_minutes_window = sum(r["minutes_window"] for r in rows)
    total_minutes_all = sum(minutes_total_by_v.values())
    return {
        "days": days,
        "today": today,
        "cutoff": cutoff,
        "maintenance_total_paise": maintenance_total_paise,
        "maintenance_window_paise": maintenance_window_paise,
        "fuel_total_paise": fuel_total_paise,
        "fuel_window_paise": fuel_window_paise,
        "fine_total_paise": fine_total_paise,
        "fine_window_paise": fine_window_paise,
        "daily_operating_total_paise": daily_operating_total_paise,
        "window_operating_paise": window_operating_paise,
        "completed_hours_window": round(total_minutes_window / 60, 1),
        "completed_hours_total": round(total_minutes_all / 60, 1),
        "vehicle_rows": rows,
    }
